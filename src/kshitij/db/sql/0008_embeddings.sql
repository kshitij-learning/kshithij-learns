-- Baseline §11 `embedding_meta`, M3 (B05): every vector is stamped with the model, size and
-- task type that made it and a hash of the text it came from, so a re-embedding with another
-- model can never be mixed with the old vectors; concept search gets its HNSW index; the
-- embedding model gets a price; embedding calls are ledger rows without a prompt file.

ALTER TABLE concept_nodes
  ADD COLUMN embedding_model        TEXT,
  ADD COLUMN embedding_dim          INT CHECK (embedding_dim > 0),
  ADD COLUMN embedding_task         TEXT,
  ADD COLUMN embedding_text_sha256  TEXT CHECK (length(embedding_text_sha256) = 64),
  ADD COLUMN embedded_at            TIMESTAMPTZ,
  ADD CONSTRAINT concept_nodes_embedding_stamped CHECK (
    num_nulls(embedding, embedding_model, embedding_dim, embedding_task,
              embedding_text_sha256, embedded_at) IN (0, 6));

ALTER TABLE questions
  ADD COLUMN embedding_model        TEXT,
  ADD COLUMN embedding_dim          INT CHECK (embedding_dim > 0),
  ADD COLUMN embedding_task         TEXT,
  ADD COLUMN embedding_text_sha256  TEXT CHECK (length(embedding_text_sha256) = 64),
  ADD COLUMN embedded_at            TIMESTAMPTZ,
  ADD CONSTRAINT questions_embedding_stamped CHECK (
    num_nulls(question_embedding, embedding_model, embedding_dim, embedding_task,
              embedding_text_sha256, embedded_at) IN (0, 6));

-- Cosine distance, as for questions (0003).
CREATE INDEX idx_concept_nodes_embedding ON concept_nodes USING hnsw (embedding vector_cosine_ops);

-- An embedding call has no prompt file; a NULL version skips the prompt foreign key.
ALTER TABLE llm_calls ALTER COLUMN prompt_version DROP NOT NULL;

-- cloud.google.com/vertex-ai/generative-ai/pricing, 25 Nov 2026: Gemini Embedding input
-- $0.00015 per 1,000 tokens online, $0.00012 batch; output is not charged. The page lists one
-- (global) rate, but the model is served only on regional endpoints (asia-south1 is used), so
-- the regional row carries the same rate until an invoice shows otherwise (B05 open question).
INSERT INTO model_prices
  (model, mode, endpoint, input_per_mtok, output_per_mtok, cached_per_mtok, valid_from, valid_to, source)
VALUES
  ('gemini-embedding-001', 'live',  'global',   0.15, 0, 0, '2026-11-22', NULL, 'vertex pricing page, 2026-11-25'),
  ('gemini-embedding-001', 'live',  'regional', 0.15, 0, 0, '2026-11-22', NULL, 'vertex pricing page (global rate), 2026-11-25'),
  ('gemini-embedding-001', 'batch', 'global',   0.12, 0, 0, '2026-11-22', NULL, 'vertex pricing page, 2026-11-25');
