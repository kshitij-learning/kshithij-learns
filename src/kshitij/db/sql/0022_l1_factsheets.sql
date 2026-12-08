-- B20 (baseline v0.34): L1, the core factsheet, reconciled to its contract (C6).
--
-- The model writes definitions, formulae (or why there are none), the solution path and the
-- execution slips ("traps"). Counts are not the model's: `evidence` is counted in SQL over
-- the mapped papers when faculty approve the factsheet (S1). A row exists only once faculty
-- approve it; drafts wait in review_items.
ALTER TABLE concept_factsheets
  ADD COLUMN no_formulae_reason TEXT,
  ADD COLUMN traps JSONB CHECK (traps IS NULL OR jsonb_typeof(traps) = 'array'),
  ADD COLUMN evidence JSONB CHECK (evidence IS NULL OR jsonb_typeof(evidence) = 'object'),
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ADD CONSTRAINT concept_factsheets_formulae_array
    CHECK (formulae IS NULL OR jsonb_typeof(formulae) = 'array'),
  ADD CONSTRAINT concept_factsheets_approval
    CHECK (NOT faculty_approved OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));

-- Students read an approved factsheet of a concept they can see (fixture or published),
-- enforced here rather than by each query (0005 granted the read).
ALTER TABLE concept_factsheets ENABLE ROW LEVEL SECURITY;
CREATE POLICY students_see_served_factsheets ON concept_factsheets FOR SELECT
  TO student_api_role
  USING (faculty_approved AND EXISTS (SELECT 1 FROM concept_nodes c
                                      WHERE c.concept_id = concept_factsheets.concept_id));
CREATE POLICY studio_builds_factsheets ON concept_factsheets FOR ALL TO studio_api_role
  USING (true) WITH CHECK (true);
