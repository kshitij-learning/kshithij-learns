-- Extraction extension to the v5 schema (PROPOSED additions; not in the v5 design documents).
-- 1) Join keys so an NTA answer key can be matched deterministically.
ALTER TABLE questions        ADD COLUMN IF NOT EXISTS source_question_id TEXT;      -- NTA "Question Id" from the PDF text layer
ALTER TABLE question_options ADD COLUMN IF NOT EXISTS source_option_id   TEXT;      -- NTA option id from the PDF text layer
CREATE UNIQUE INDEX IF NOT EXISTS uq_questions_source ON questions(paper_id, source_question_id);
-- 2) v5 has correct_answer / is_correct NOT NULL, but NTA question PDFs carry NO answer key. Allow "unknown" until the key is ingested.
ALTER TABLE questions        ALTER COLUMN correct_answer DROP NOT NULL;
ALTER TABLE question_options ALTER COLUMN is_correct     DROP NOT NULL;
ALTER TABLE questions        ADD COLUMN IF NOT EXISTS answer_status TEXT NOT NULL DEFAULT 'pending'
    CHECK (answer_status IN ('pending','nta_key','faculty_verified'));
ALTER TABLE questions        ADD COLUMN IF NOT EXISTS needs_review BOOLEAN NOT NULL DEFAULT false;   -- extraction flagged this question
-- 3) concept_signal vocabulary is model-neutral now ('haiku' in v5 becomes 'llm').
-- 4) Vector index (v5 defines the column but no index). Cosine distance, matching gemini-embedding-001 usage.
CREATE INDEX IF NOT EXISTS idx_questions_embedding ON questions USING hnsw (question_embedding vector_cosine_ops);
-- 5) Audit trail: one row per model call so cost and failures are measurable.
CREATE TABLE IF NOT EXISTS extraction_runs (
  run_id        BIGSERIAL PRIMARY KEY,
  paper_id      TEXT REFERENCES papers(paper_id),
  stage         TEXT NOT NULL,                  -- transcribe | embed | concept_signal3 | concept_signal4
  model         TEXT NOT NULL,
  pages         TEXT,                           -- e.g. '19-28'
  input_tokens  INT, output_tokens INT, thinking_tokens INT,
  status        TEXT NOT NULL DEFAULT 'ok',     -- ok | schema_invalid | retried | failed
  detail        TEXT,
  created_at    TIMESTAMPTZ DEFAULT now()
);
-- 6) Diagrams and tables that are part of a question (v5 has no place for them). Store the cropped image in object storage; keep the URI here.
CREATE TABLE IF NOT EXISTS question_assets (
  asset_id    BIGSERIAL PRIMARY KEY,
  question_id TEXT NOT NULL REFERENCES questions(question_id),
  kind        TEXT NOT NULL CHECK (kind IN ('diagram','table','page_image')),
  storage_uri TEXT NOT NULL,
  page        INT,
  note        TEXT,
  created_at  TIMESTAMPTZ DEFAULT now()
);
