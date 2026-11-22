CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE concept_nodes (
  concept_id       TEXT PRIMARY KEY,        -- e.g. 'MAT.FUNC.DOMAIN'
  subject          TEXT NOT NULL,            -- Mathematics | Physics | Chemistry | Biology
  level            INT  NOT NULL,            -- 1=Subject .. 5=Concept
  parent_id        TEXT REFERENCES concept_nodes(concept_id),
  name             TEXT NOT NULL,
  ncert_chapter_ref TEXT,
  embedding        VECTOR(768),              -- [V5] Concept Mapper Signal 2, via Vertex AI gemini-embedding-001
  created_at       TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE papers (
  paper_id     TEXT PRIMARY KEY,             -- e.g. 'JEE_APR26_4S1'
  exam_type    TEXT NOT NULL,                 -- jee_mains | jee_advanced | bitsat | eamcet
  year         INT NOT NULL,
  session      TEXT,                          -- shift/session label
  source_format TEXT,                          -- 'zip_images' | 'nta_text'
  source_file_hash TEXT UNIQUE,          -- SHA-256 of the raw upload -- catches exact re-uploads for free, before any processing
  ingested_at  TIMESTAMPTZ DEFAULT now(),
  UNIQUE (exam_type, year, session)      -- [V5 fix] catches the SAME exam uploaded as a different file (re-scan, different compression)
);

CREATE TABLE misconceptions (
  misconception_id   TEXT PRIMARY KEY,
  statement          TEXT NOT NULL,
  correct_conception TEXT NOT NULL,
  why_held           TEXT,
  symptom            TEXT,
  paper_evidence     TEXT,
  remediation        TEXT NOT NULL,
  student_friendly_explanation TEXT NOT NULL,
  severity           TEXT,        -- Critical | Very High | High | Medium | Low
  scope              TEXT DEFAULT 'single',   -- [V5] 'single' | 'cross_concept'
  faculty_approved   BOOLEAN DEFAULT false
);

CREATE TABLE students (
  student_id    UUID PRIMARY KEY,
  name          TEXT,
  target_exam   TEXT,
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE mock_exams (
  mock_exam_id  BIGSERIAL PRIMARY KEY,
  exam_type     TEXT NOT NULL,
  scheduled_for TIMESTAMPTZ,
  faculty_approved BOOLEAN DEFAULT false
);

CREATE TABLE concept_edges (
  edge_id          BIGSERIAL PRIMARY KEY,
  from_concept_id  TEXT REFERENCES concept_nodes(concept_id),
  to_concept_id    TEXT REFERENCES concept_nodes(concept_id),
  edge_type        TEXT NOT NULL,            -- [V5] 'prerequisite' | 'co_tested_with'
  -- prerequisite fields (v4.0, unchanged):
  blocking_weight  FLOAT,
  prior_tier       TEXT,                     -- uninformative|informed_high|...|locked_low
  prior_alpha      FLOAT,
  prior_beta       FLOAT,
  faculty_permanent BOOLEAN DEFAULT false,
  -- co_tested_with fields [V5]:
  co_occurrence_count INT,
  co_occurrence_freq  FLOAT,
  faculty_approved    BOOLEAN DEFAULT false,
  UNIQUE(from_concept_id, to_concept_id, edge_type)
);

CREATE TABLE questions (
  question_id      TEXT PRIMARY KEY,          -- e.g. 'JEE_APR26_4S1_Q001'
  paper_id         TEXT REFERENCES papers(paper_id),
  exam_type        TEXT NOT NULL,
  subject          TEXT NOT NULL,
  question_text    TEXT NOT NULL,
  question_type    TEXT NOT NULL,              -- MCQ | numeric
  correct_answer   TEXT NOT NULL,
  order_in_paper   INT NOT NULL,
  section          TEXT,                       -- Section A | Section B
  primary_concept_id  TEXT REFERENCES concept_nodes(concept_id),
  concept_confidence  FLOAT,
  concept_signal      TEXT,                    -- lexical | lexical+semantic | haiku
  is_multi_concept     BOOLEAN DEFAULT false,   -- [V5]
  question_embedding    VECTOR(768),             -- [V5] dedup + similar-question retrieval, via Vertex AI gemini-embedding-001
  created_at       TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE concept_factsheets (
  concept_id           TEXT PRIMARY KEY REFERENCES concept_nodes(concept_id),
  definitions          JSONB,
  formulae             JSONB,
  solution_path_tree   JSONB,     -- branching tree: correct + wrong (misconception-linked) paths
  faculty_approved     BOOLEAN DEFAULT false
);

CREATE TABLE exam_overlays (
  concept_id        TEXT REFERENCES concept_nodes(concept_id),
  exam_type          TEXT NOT NULL,
  in_scope           BOOLEAN,
  weightage          TEXT,        -- high | medium | low
  difficulty_range   INT4RANGE,
  question_templates JSONB,       -- named structural patterns, see L9 for generation use
  PRIMARY KEY (concept_id, exam_type)
);

CREATE TABLE learning_objectives (
  lo_id             BIGSERIAL PRIMARY KEY,
  concept_id        TEXT REFERENCES concept_nodes(concept_id),
  technical_statement TEXT,
  student_facing_statement TEXT,
  bloom_level       TEXT,
  mastery_criteria  TEXT,
  weekly_volume     INT
);

CREATE TABLE misconception_concept_links (
  misconception_id  TEXT REFERENCES misconceptions(misconception_id),
  concept_id        TEXT REFERENCES concept_nodes(concept_id),
  PRIMARY KEY (misconception_id, concept_id)
);

CREATE TABLE trigger_features (
  misconception_id   TEXT REFERENCES misconceptions(misconception_id),
  token              TEXT NOT NULL,             -- from ~35-token controlled vocabulary
  source_concept_id  TEXT REFERENCES concept_nodes(concept_id),  -- [V5] which vocabulary
  PRIMARY KEY (misconception_id, token)
);

CREATE TABLE distractor_templates (
  template_id             TEXT PRIMARY KEY,
  misconception_id        TEXT REFERENCES misconceptions(misconception_id),
  question_type_id        TEXT,        -- links to question_type_templates (L9)
  trigger_condition        JSONB,       -- required_components (single or [V5] per-concept)
  wrong_reasoning_chain_template TEXT,  -- [PARAM] slots
  how_it_catches           TEXT,
  param_defaults           JSONB,
  report_display_priority  TEXT,        -- HIGH | LOW
  staged                   BOOLEAN DEFAULT true,   -- staged draft until L5 approved
  faculty_approved         BOOLEAN DEFAULT false
);

CREATE TABLE diagnostic_probes (
  probe_id           BIGSERIAL PRIMARY KEY,
  misconception_id   TEXT REFERENCES misconceptions(misconception_id),
  diagnostic_probe    TEXT NOT NULL,   -- ≤30s version
  practice_probe       TEXT NOT NULL,   -- 2-3 min version
  faculty_approved    BOOLEAN DEFAULT false
);

CREATE TABLE question_type_templates (
  template_id          TEXT PRIMARY KEY,
  concept_id           TEXT REFERENCES concept_nodes(concept_id),  -- NULL for composite
  template_type        TEXT DEFAULT 'single',    -- [V5] 'single' | 'composite'
  required_concepts    TEXT[],                    -- [V5] populated only for composite
  template_name        TEXT,
  parameter_slots      JSONB,
  difficulty_calibration JSONB,
  solution_composition  TEXT,                     -- [V5] NULL | 'sequential' (composite only)
  wrong_option_sources  JSONB,                     -- [V5] which L6+7 sets + cross-concept set
  faculty_approved     BOOLEAN DEFAULT false
);

CREATE TABLE student_gap_profiles (
  student_id       UUID REFERENCES students(student_id),
  concept_id       TEXT REFERENCES concept_nodes(concept_id),
  posterior_alpha  FLOAT,        -- Bayesian gap-probability model
  posterior_beta   FLOAT,
  total_attempts   INT DEFAULT 0,
  confirmed_gap    BOOLEAN DEFAULT false,
  last_updated     TIMESTAMPTZ,
  PRIMARY KEY (student_id, concept_id)
);

CREATE TABLE mock_exam_questions (
  mock_exam_id  BIGINT REFERENCES mock_exams(mock_exam_id),
  question_id   TEXT,          -- from questions OR generated_questions
  order_in_paper INT,
  section       TEXT,
  PRIMARY KEY (mock_exam_id, question_id)
);

CREATE TABLE question_options (
  option_id        BIGSERIAL PRIMARY KEY,
  question_id      TEXT REFERENCES questions(question_id),
  option_label     TEXT NOT NULL,              -- A | B | C | D
  option_text      TEXT NOT NULL,
  is_correct       BOOLEAN NOT NULL,
  misconception_id TEXT REFERENCES misconceptions(misconception_id)  -- NULL if correct
);

CREATE TABLE question_supporting_concepts (
  question_id  TEXT REFERENCES questions(question_id),
  concept_id   TEXT REFERENCES concept_nodes(concept_id),
  role         TEXT DEFAULT 'tool_concept',
  confidence   FLOAT,
  PRIMARY KEY (question_id, concept_id)
);

CREATE TABLE generated_questions (
  question_id      TEXT PRIMARY KEY,
  template_id       TEXT REFERENCES question_type_templates(template_id),
  generated_for_student UUID REFERENCES students(student_id),
  parameters        JSONB,
  validation_checks_passed JSONB,   -- 8-check results
  faculty_approved  BOOLEAN DEFAULT false,
  created_at        TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE student_answers (
  answer_id         BIGSERIAL PRIMARY KEY,
  student_id        UUID REFERENCES students(student_id),
  question_id       TEXT REFERENCES questions(question_id),
  chosen_option_id  BIGINT REFERENCES question_options(option_id),
  is_correct        BOOLEAN,
  misconception_shown TEXT REFERENCES misconceptions(misconception_id),
  probe_answer_correct BOOLEAN,
  answered_at       TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_concept_nodes_subject_level ON concept_nodes(subject, level);

CREATE INDEX idx_concept_edges_type ON concept_edges(edge_type);

CREATE INDEX idx_questions_primary_concept ON questions(primary_concept_id);

CREATE INDEX idx_questions_dedup ON questions(substring(question_text,1,80));
