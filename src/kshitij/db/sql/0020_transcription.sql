-- B12 (baseline v0.28): transcription of paper questions (doc 05 S2, S3).
--
-- What the model read is kept in an internal `source` schema (S6): every chunk's final output
-- and, once faculty approve a subject, each question's verbatim text. The served tables
-- (`questions`, `question_options`) are written on approval, as `approved`; students see a
-- question only when it is fixture content or published by a content release (B25), enforced
-- here by row-level security rather than by each query (as 0019 did for concept nodes).
CREATE SCHEMA source;
REVOKE ALL ON SCHEMA source FROM PUBLIC;
GRANT USAGE ON SCHEMA source TO studio_api_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA source
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO studio_api_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA source GRANT USAGE, SELECT ON SEQUENCES TO studio_api_role;

-- One row per chunk a run sent: which questions and pages, whether its last attempt passed,
-- what it cost, and that attempt's output (or the raw text if it did not parse).
CREATE TABLE source.transcriptions (
  transcription_id BIGSERIAL PRIMARY KEY,
  paper_id    TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  subject     TEXT NOT NULL,
  chunk       TEXT NOT NULL,                 -- 'all', 'Section A', 'Section A 1/2', ...
  numbers     INT[] NOT NULL,
  first_page  INT NOT NULL CHECK (first_page > 0),
  last_page   INT NOT NULL CHECK (last_page >= first_page),
  run_id      TEXT NOT NULL,
  passed      BOOLEAN NOT NULL,
  attempts    INT NOT NULL CHECK (attempts >= 0),
  cost_usd    NUMERIC(14, 8) NOT NULL DEFAULT 0,
  call_ids    UUID[] NOT NULL DEFAULT '{}',
  output      JSONB NOT NULL,
  violations  JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(violations) = 'array'),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_transcriptions_paper ON source.transcriptions (paper_id, subject);

-- The verbatim question as faculty approved it (S6: mining reads this, never a student).
CREATE TABLE source.question_text_raw (
  question_id      TEXT PRIMARY KEY REFERENCES questions(question_id) ON DELETE CASCADE,
  paper_id         TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  number           INT NOT NULL,
  text             TEXT NOT NULL,
  options          JSONB NOT NULL CHECK (jsonb_typeof(options) = 'array'),
  approved_by      TEXT NOT NULL,
  approved_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Each rendered page of a paper, for the Studio's page-beside-transcription view and for
-- cropping diagrams (B12 decision 2). Named by the paper file's hash and the page number.
CREATE TABLE paper_pages (
  paper_id    TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  page        INT  NOT NULL CHECK (page > 0),
  storage_uri TEXT NOT NULL,
  width       INT  NOT NULL CHECK (width > 0),
  height      INT  NOT NULL CHECK (height > 0),
  PRIMARY KEY (paper_id, page)
);

ALTER TABLE questions
  ADD COLUMN status TEXT NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft', 'approved', 'published')),
  ADD COLUMN transcribed_by TEXT,
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE question_options ADD COLUMN position SMALLINT;
ALTER TABLE question_assets ADD COLUMN box JSONB
  CHECK (box IS NULL OR (jsonb_typeof(box) = 'array' AND jsonb_array_length(box) = 4));

ALTER TABLE questions ENABLE ROW LEVEL SECURITY;
CREATE POLICY students_see_served_questions ON questions FOR SELECT TO student_api_role
  USING (fixture OR status = 'published');
CREATE POLICY studio_builds_questions ON questions FOR ALL TO studio_api_role
  USING (true) WITH CHECK (true);
ALTER TABLE question_options ENABLE ROW LEVEL SECURITY;
CREATE POLICY students_see_served_options ON question_options FOR SELECT TO student_api_role
  USING (fixture OR EXISTS (SELECT 1 FROM questions q
                            WHERE q.question_id = question_options.question_id
                              AND q.status = 'published'));
CREATE POLICY studio_builds_options ON question_options FOR ALL TO studio_api_role
  USING (true) WITH CHECK (true);

-- Pages and assets are studio work; students never see a paper.
REVOKE ALL ON paper_pages, question_assets FROM student_api_role;
