-- Milestone 4 rest (baseline v0.30): answer keys (B13), dedupe (B14), concept mapping (B15).

-- B13: every version of a paper's NTA answer key, as uploaded. The newest version is the one
-- joined; an older one is kept so a revised key can be compared and audited.
CREATE TABLE answer_keys (
  paper_id     TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
  version      INT  NOT NULL CHECK (version > 0),
  source       TEXT NOT NULL,                 -- where the key came from (URL, file, 'test')
  sha256       TEXT NOT NULL,                 -- of the entries, to refuse an identical re-upload
  entries      JSONB NOT NULL CHECK (jsonb_typeof(entries) = 'array'),
  uploaded_by  TEXT NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (paper_id, version),
  UNIQUE (paper_id, sha256)
);
ALTER TABLE questions ADD COLUMN answer_key_version INT;

-- B14: a normalised-text hash for exact duplicates; near duplicates by vector similarity.
-- Both are flagged for faculty, never merged (baseline M2).
ALTER TABLE questions ADD COLUMN text_hash TEXT;
CREATE INDEX idx_questions_text_hash ON questions (text_hash);
DROP INDEX IF EXISTS idx_questions_dedup;   -- the first-80-characters index M2 replaces
CREATE TABLE question_duplicates (
  question_id   TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
  duplicate_of  TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
  kind          TEXT NOT NULL CHECK (kind IN ('exact', 'near')),
  similarity    REAL NOT NULL CHECK (similarity BETWEEN -1 AND 1),
  threshold     REAL NOT NULL,
  status        TEXT NOT NULL DEFAULT 'flagged' CHECK (status IN ('flagged', 'confirmed', 'dismissed')),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (question_id, duplicate_of),
  CHECK (question_id <> duplicate_of)
);

-- B15: every mapping decision, which signal decided it, its candidates and why. The latest
-- applied row is what `questions.primary_concept_id` holds.
CREATE TABLE concept_mappings (
  mapping_id    BIGSERIAL PRIMARY KEY,
  question_id   TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
  run_id        TEXT NOT NULL,
  signal        TEXT NOT NULL CHECK (signal IN ('lexical', 'lexical+semantic', 'llm')),
  concept_id    TEXT REFERENCES concept_nodes(concept_id),
  confidence    REAL CHECK (confidence BETWEEN 0 AND 1),
  candidates    JSONB NOT NULL CHECK (jsonb_typeof(candidates) = 'array'),
  supporting    JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(supporting) = 'array'),
  reason        TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL CHECK (status IN ('applied', 'review')),
  cost_usd      NUMERIC(14, 8) NOT NULL DEFAULT 0,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_concept_mappings_question ON concept_mappings (question_id, mapping_id DESC);

REVOKE ALL ON answer_keys, question_duplicates, concept_mappings FROM student_api_role;
