-- B24 + B25 (baseline v0.40): L6+7 distractor templates, L8 probes with their key checked by
-- an independent solve, option -> misconception matching, and the card release.
--
-- Rows are written only when faculty approve the concept's item (L6+7, L8, L1 back-links) or
-- the question's item (matching). Cards stay in diagnostic_cards (B29); a release is a
-- content version moved from draft to published by approving its `content_release` item.

-- L6+7 (doc 11; C6: `fix_cue` had no column).
ALTER TABLE distractor_templates
  ADD COLUMN concept_id TEXT REFERENCES concept_nodes(concept_id),
  ADD COLUMN fix_cue TEXT,
  ADD COLUMN position INT NOT NULL DEFAULT 0,
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD CONSTRAINT distractor_templates_priority
    CHECK (report_display_priority IS NULL OR report_display_priority IN ('HIGH', 'LOW')),
  ADD CONSTRAINT distractor_templates_defaults_object
    CHECK (param_defaults IS NULL OR jsonb_typeof(param_defaults) = 'object'),
  ADD CONSTRAINT distractor_templates_approval
    CHECK (NOT faculty_approved OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));
CREATE INDEX idx_distractor_templates_concept ON distractor_templates (concept_id);
CREATE INDEX idx_distractor_templates_misconception ON distractor_templates (misconception_id);

-- L8 (doc 12): the 30-second probe keeps its stem in diagnostic_probe and its options and key
-- in the B29 columns; the option the wrong belief produces, the practice problem's answer and
-- the independent solve's verdict are new.
ALTER TABLE diagnostic_probes
  ADD COLUMN misconception_label TEXT CHECK (misconception_label ~ '^[A-D]$'),
  ADD COLUMN practice_answer TEXT,
  ADD COLUMN key_check JSONB CHECK (key_check IS NULL OR jsonb_typeof(key_check) = 'object'),
  ADD COLUMN position INT NOT NULL DEFAULT 0,
  ADD COLUMN prompt_version TEXT,
  ADD COLUMN item_id UUID REFERENCES review_items(item_id),
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD CONSTRAINT diagnostic_probes_two_labels
    CHECK (misconception_label IS NULL OR misconception_label <> correct_label),
  ADD CONSTRAINT diagnostic_probes_approval
    CHECK (NOT faculty_approved OR (approved_by IS NOT NULL AND approved_at IS NOT NULL));
CREATE INDEX idx_diagnostic_probes_misconception ON diagnostic_probes (misconception_id);

-- Every independent solve of a staged probe (§6.4), so the catch rate can be reported: what
-- the draft said, what the solver computed, and whether faculty later changed that probe.
CREATE TABLE probe_key_checks (
  check_id      BIGSERIAL PRIMARY KEY,
  item_id       UUID NOT NULL REFERENCES review_items(item_id),
  concept_id    TEXT NOT NULL REFERENCES concept_nodes(concept_id),
  position      INT NOT NULL CHECK (position >= 0),
  part          TEXT NOT NULL CHECK (part IN ('diagnostic', 'practice')),
  stated        TEXT NOT NULL,
  solved        TEXT,
  agrees        BOOLEAN,             -- NULL: the solver could not decide
  call_id       UUID,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (item_id, position, part)
);

-- Option -> misconception matching (C2, C4), one row per wrong option once faculty approve
-- its question's `option_match` item. `question_options.misconception_id` mirrors it.
CREATE TABLE option_diagnoses (
  option_id               BIGINT PRIMARY KEY REFERENCES question_options(option_id),
  question_id             TEXT NOT NULL REFERENCES questions(question_id),
  kind                    TEXT NOT NULL CHECK (kind IN ('misconception', 'execution_slip',
                            'unmapped')),
  misconception_id        TEXT REFERENCES misconceptions(misconception_id),
  distractor_template_id  TEXT REFERENCES distractor_templates(template_id),
  slip_pattern            TEXT CHECK (slip_pattern IS NULL OR slip_pattern ~ '^[a-z][a-z0-9_]{2,60}$'),
  confidence              NUMERIC(3, 2) CHECK (confidence BETWEEN 0 AND 1),
  what_you_calculated     TEXT,
  what_happened           TEXT,
  correct_step            TEXT,
  params                  JSONB CHECK (params IS NULL OR jsonb_typeof(params) = 'object'),
  item_id                 UUID NOT NULL REFERENCES review_items(item_id),
  approved_by             TEXT NOT NULL,
  approved_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((kind = 'misconception') = (misconception_id IS NOT NULL)),
  CHECK ((kind = 'misconception') = (what_you_calculated IS NOT NULL)),
  CHECK ((kind = 'execution_slip') = (slip_pattern IS NOT NULL)),
  CHECK ((kind = 'execution_slip') = (what_happened IS NOT NULL AND correct_step IS NOT NULL)),
  CHECK (distractor_template_id IS NULL OR kind = 'misconception')
);
CREATE INDEX idx_option_diagnoses_question ON option_diagnoses (question_id);

-- A release: which concepts' cards a draft version holds, and its review item.
ALTER TABLE content_versions
  ADD COLUMN scope_id TEXT,
  ADD COLUMN summary JSONB CHECK (summary IS NULL OR jsonb_typeof(summary) = 'object'),
  ADD COLUMN item_id UUID REFERENCES review_items(item_id);

-- Build-time tables stay invisible to students (§8); cards carry what students see.
REVOKE ALL ON probe_key_checks, option_diagnoses FROM student_api_role;
