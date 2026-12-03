-- B11 (baseline v0.26): paper intake and layout.
--
-- `papers` (0001) gains where the upload is stored, who uploaded it and its intake state:
-- uploaded → parsed → valid | invalid. The layout read from the PDF's text layer lives in
-- `paper_questions` and `paper_question_options` until B12 transcribes the questions; the
-- `questions` table needs question text, which does not exist yet. Rows keep the order they
-- were read in (`position`), so a layout with repeated numbers is still stored and validation
-- names the problem instead of the insert failing.
ALTER TABLE papers
  ADD COLUMN question_paper_name TEXT,
  ADD COLUMN filename     TEXT,
  ADD COLUMN size_bytes   BIGINT CHECK (size_bytes > 0),
  ADD COLUMN pages        INT CHECK (pages > 0),
  ADD COLUMN storage_uri  TEXT,
  ADD COLUMN uploaded_by  TEXT,
  ADD COLUMN state        TEXT NOT NULL DEFAULT 'uploaded'
    CHECK (state IN ('uploaded', 'parsed', 'valid', 'invalid')),
  ADD COLUMN issues       JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(issues) = 'array'),
  ADD COLUMN parsed_at    TIMESTAMPTZ,
  ADD COLUMN validated_at TIMESTAMPTZ;

CREATE TABLE paper_questions (
  paper_id           TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  position           INT  NOT NULL CHECK (position > 0),       -- order read from the PDF
  number             INT  NOT NULL,                            -- NTA "Question Number"
  source_question_id TEXT NOT NULL,                            -- NTA "Question Id"
  question_type      TEXT NOT NULL CHECK (question_type IN ('MCQ', 'SA')),
  subject            TEXT,
  section            TEXT,
  page               INT  NOT NULL CHECK (page > 0),
  PRIMARY KEY (paper_id, position)
);

CREATE TABLE paper_question_options (
  paper_id         TEXT     NOT NULL,
  position         INT      NOT NULL,
  option_index     SMALLINT NOT NULL CHECK (option_index BETWEEN 1 AND 6),
  source_option_id TEXT     NOT NULL,                          -- NTA option id
  PRIMARY KEY (paper_id, position, option_index),
  FOREIGN KEY (paper_id, position) REFERENCES paper_questions (paper_id, position)
    ON DELETE CASCADE
);

-- Intake is studio work: the studio role gets these through 0012's default privileges; the
-- student runtime never sees a paper's layout.
REVOKE ALL ON papers, paper_questions, paper_question_options FROM student_api_role;
