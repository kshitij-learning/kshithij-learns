-- Reverses 0019.
DROP POLICY studio_builds_concepts ON concept_nodes;
DROP POLICY students_see_served_concepts ON concept_nodes;
ALTER TABLE concept_nodes DISABLE ROW LEVEL SECURITY;
ALTER TABLE concept_edges
  DROP CONSTRAINT concept_edges_not_self,
  DROP CONSTRAINT concept_edges_prior_tier,
  DROP COLUMN approved_at,
  DROP COLUMN approved_by,
  DROP COLUMN flags,
  DROP COLUMN reason;
DROP TABLE graph_sources;
DROP TABLE concept_sources;
DROP INDEX idx_concept_nodes_chapter;
ALTER TABLE concept_nodes
  DROP CONSTRAINT concept_nodes_phrasing_array,
  ALTER COLUMN typical_phrasing TYPE TEXT USING typical_phrasing::text;
ALTER TABLE concept_nodes
  DROP COLUMN updated_at,
  DROP COLUMN built_by,
  DROP COLUMN position,
  DROP COLUMN chapter_id,
  DROP COLUMN status;
