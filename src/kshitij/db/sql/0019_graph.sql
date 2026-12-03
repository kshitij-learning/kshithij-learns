-- B10 (baseline v0.27): the concept graph, built from source (D3).
--
-- A node is written as `draft` when Pass 1 stages its chapter, becomes `approved` when
-- faculty approve the chapter in the Studio, and `published` only when a content release
-- (B25) serves it. Students see fixture nodes and published nodes only, enforced here by
-- row-level security rather than by each query.
ALTER TABLE concept_nodes
  ADD COLUMN status TEXT NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft', 'approved', 'published')),
  ADD COLUMN chapter_id TEXT,                          -- the node's level-2 ancestor
  ADD COLUMN position INT NOT NULL DEFAULT 0,          -- order among its siblings
  ADD COLUMN built_by TEXT,
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
-- Pass 2's phrasings (0002 made the column TEXT): two or three question stems per concept.
-- `enrichment_status` (0002) turns 'done' when they are written.
ALTER TABLE concept_nodes
  ALTER COLUMN typical_phrasing TYPE JSONB USING
    CASE WHEN typical_phrasing IS NULL THEN NULL ELSE jsonb_build_array(typical_phrasing) END,
  ADD CONSTRAINT concept_nodes_phrasing_array
    CHECK (typical_phrasing IS NULL OR jsonb_typeof(typical_phrasing) = 'array');
CREATE INDEX idx_concept_nodes_chapter ON concept_nodes (subject, chapter_id);

-- The source lines behind each node: which document, which line, and the line's text, so a
-- citation can always be shown beside the node (D3).
CREATE TABLE concept_sources (
  concept_id    TEXT NOT NULL REFERENCES concept_nodes(concept_id) ON DELETE CASCADE,
  source        TEXT NOT NULL CHECK (source IN ('JEE', 'CBSE')),
  line          INT  NOT NULL CHECK (line > 0),
  text          TEXT NOT NULL,
  source_sha256 TEXT NOT NULL,
  PRIMARY KEY (concept_id, source, line)
);

-- Each committed source text a run read, by hash: a later syllabus is a new row, and the
-- drift report compares what the graph cites with what the current text says.
CREATE TABLE graph_sources (
  subject     TEXT NOT NULL,
  source      TEXT NOT NULL CHECK (source IN ('JEE', 'CBSE')),
  sha256      TEXT NOT NULL,
  file        TEXT NOT NULL,
  lines       INT  NOT NULL CHECK (lines > 0),
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (subject, source, sha256)
);

-- Prerequisite edges are written only when faculty approve them (Pass 3, B10 decision 3).
ALTER TABLE concept_edges
  ADD COLUMN reason TEXT,
  ADD COLUMN flags JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(flags) = 'array'),
  ADD COLUMN approved_by TEXT,
  ADD COLUMN approved_at TIMESTAMPTZ,
  ADD CONSTRAINT concept_edges_prior_tier CHECK (prior_tier IS NULL OR prior_tier IN
    ('informed_high', 'informed_high_strong', 'sometimes', 'informed_low', 'uninformative')),
  ADD CONSTRAINT concept_edges_not_self CHECK (from_concept_id <> to_concept_id);

ALTER TABLE concept_nodes ENABLE ROW LEVEL SECURITY;
CREATE POLICY students_see_served_concepts ON concept_nodes FOR SELECT TO student_api_role
  USING (fixture OR status = 'published');
CREATE POLICY studio_builds_concepts ON concept_nodes FOR ALL TO studio_api_role
  USING (true) WITH CHECK (true);

-- Graph building is studio work (0012's default privileges); students never read sources.
REVOKE ALL ON concept_sources, graph_sources FROM student_api_role;
