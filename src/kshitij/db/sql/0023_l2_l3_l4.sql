-- B21 (baseline v0.36): L2 exam overlay, L3 learning objectives, L4 prerequisite strength.
--
-- Rows are written only when faculty approve a layer item; drafts wait in review_items.
-- Counts are never the model's (S1): `weightage` and `evidence` are computed in SQL when
-- faculty approve the overlay.

-- L2: one overlay per concept per exam type.
ALTER TABLE exam_overlays
  ADD COLUMN difficulty_label TEXT CHECK (difficulty_label IS NULL OR difficulty_label IN
    ('Easy', 'Easy-Medium', 'Medium', 'Medium-Hard', 'Hard')),
  ADD COLUMN difficulty_reason TEXT,
  ADD COLUMN evidence JSONB CHECK (evidence IS NULL OR jsonb_typeof(evidence) = 'object'),
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN faculty_approved BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ADD CONSTRAINT exam_overlays_weightage CHECK (weightage IS NULL OR weightage IN
    ('high', 'medium', 'low')),
  ADD CONSTRAINT exam_overlays_templates_array
    CHECK (question_templates IS NULL OR jsonb_typeof(question_templates) = 'array'),
  ADD CONSTRAINT exam_overlays_approval
    CHECK (NOT faculty_approved OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));

-- L3: 1-3 objectives per concept, replaced as a set when faculty approve.
ALTER TABLE learning_objectives
  ADD COLUMN position INT NOT NULL DEFAULT 0,
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN faculty_approved BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD CONSTRAINT learning_objectives_bloom CHECK (bloom_level IS NULL OR bloom_level IN
    ('remember', 'understand', 'apply', 'analyse', 'evaluate', 'create')),
  ADD CONSTRAINT learning_objectives_mastery_number
    CHECK (mastery_criteria IS NULL OR mastery_criteria ~ '[0-9]'),
  ADD CONSTRAINT learning_objectives_approval
    CHECK (NOT faculty_approved OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));
CREATE INDEX learning_objectives_concept ON learning_objectives (concept_id, position);

-- L4: the locked prerequisite edges gain a strength and a rationale; the edges themselves
-- are the graph's (B10) and do not change here.
ALTER TABLE concept_edges
  ADD COLUMN strength TEXT CHECK (strength IS NULL OR strength IN ('hard', 'soft')),
  ADD COLUMN rationale TEXT,
  ADD CONSTRAINT concept_edges_blocking_weight
    CHECK (blocking_weight IS NULL OR blocking_weight BETWEEN 0 AND 1);

-- One approved L4 review per concept: who approved it, and the prerequisites the model or
-- faculty think are missing (for the next graph version, never written as edges).
CREATE TABLE concept_prerequisite_reviews (
  concept_id     TEXT PRIMARY KEY REFERENCES concept_nodes(concept_id),
  missing        JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(missing) = 'array'),
  prompt_version TEXT,
  item_id        UUID REFERENCES review_items(item_id),
  approved_by    TEXT NOT NULL,
  approved_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Students read approved objectives of concepts they can see (0005 granted the read).
ALTER TABLE learning_objectives ENABLE ROW LEVEL SECURITY;
CREATE POLICY students_see_served_objectives ON learning_objectives FOR SELECT
  TO student_api_role
  USING (faculty_approved AND EXISTS (SELECT 1 FROM concept_nodes c
                                      WHERE c.concept_id = learning_objectives.concept_id));
CREATE POLICY studio_builds_objectives ON learning_objectives FOR ALL TO studio_api_role
  USING (true) WITH CHECK (true);
REVOKE ALL ON exam_overlays, concept_prerequisite_reviews FROM student_api_role;
