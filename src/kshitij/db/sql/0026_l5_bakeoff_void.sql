-- B23 follow-up (baseline v0.39): a bake-off run can be voided. A voided run's pending blind
-- items are withdrawn (rejected with an audit entry) and it can never be scored, promoted or
-- matched for recall. A run whose arms fail part-way is voided automatically.
ALTER TABLE eval.l5_bakeoff_runs
  ADD COLUMN voided_at   TIMESTAMPTZ,
  ADD COLUMN voided_by   TEXT,
  ADD COLUMN void_reason TEXT,
  ADD CONSTRAINT l5_bakeoff_runs_void CHECK (
    (voided_at IS NULL) = (voided_by IS NULL)
    AND (voided_at IS NULL) = (void_reason IS NULL)
    AND (voided_at IS NULL OR promoted_at IS NULL)
  );
