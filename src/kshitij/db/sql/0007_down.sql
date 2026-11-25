-- Reverses 0007. Ledger rows written by B04b (batch and cache statuses) must be removed first.
ALTER TABLE llm_calls DROP CONSTRAINT llm_calls_status_check;
ALTER TABLE llm_calls ADD CONSTRAINT llm_calls_status_check CHECK (status IN ('ok',
  'schema_invalid', 'blocked', 'truncated', 'error', 'timeout', 'circuit_open', 'budget_stop',
  'cache_hit'));
DROP INDEX idx_llm_calls_batch;
ALTER TABLE llm_calls DROP COLUMN batch_id;
DROP TABLE llm_context_caches;
DROP TABLE llm_batch_items;
DROP TABLE llm_batches;
DELETE FROM model_prices WHERE mode = 'batch';
ALTER TABLE model_prices DROP COLUMN cache_storage_per_mtok_hour;
