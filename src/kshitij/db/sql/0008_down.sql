-- Reverses 0008. Embedding ledger rows (prompt_version NULL) must be removed first.
DELETE FROM model_prices WHERE model = 'gemini-embedding-001';
ALTER TABLE llm_calls ALTER COLUMN prompt_version SET NOT NULL;
DROP INDEX idx_concept_nodes_embedding;
ALTER TABLE questions
  DROP CONSTRAINT questions_embedding_stamped,
  DROP COLUMN embedding_model, DROP COLUMN embedding_dim, DROP COLUMN embedding_task,
  DROP COLUMN embedding_text_sha256, DROP COLUMN embedded_at;
ALTER TABLE concept_nodes
  DROP CONSTRAINT concept_nodes_embedding_stamped,
  DROP COLUMN embedding_model, DROP COLUMN embedding_dim, DROP COLUMN embedding_task,
  DROP COLUMN embedding_text_sha256, DROP COLUMN embedded_at;
