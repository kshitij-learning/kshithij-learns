-- Baseline §6.5 C1/C3/C4, §8, §11 (B29): content versions, the precompiled diagnostic cards
-- the runtime serves, structured probes, and an explicit `fixture` flag on every shared table
-- fixture content writes to (B29 decision 1, amended).

-- A release of student-facing content. Cards of a published version never change (§5); the
-- runtime serves one pinned version (KSHITIJ_CONTENT_VERSION), and prod refuses a fixture one.
CREATE TABLE content_versions (
  version_id    TEXT PRIMARY KEY CHECK (version_id ~ '^[a-z0-9][a-z0-9._-]{2,80}$'),
  label         TEXT NOT NULL,
  fixture       BOOLEAN NOT NULL,
  state         TEXT NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'published', 'retired')),
  created_by    TEXT NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  published_by  TEXT,
  published_at  TIMESTAMPTZ,
  CHECK ((state = 'draft') = (published_at IS NULL) AND (published_at IS NULL) = (published_by IS NULL)),
  -- A fixture version is named as one, so logs and headers show it.
  CHECK (fixture = (version_id LIKE 'fixture-%'))
);

-- Versions only move forward: draft -> published -> retired.
CREATE FUNCTION content_versions_forward_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state = 'published' AND NEW.state NOT IN ('published', 'retired')
     OR OLD.state = 'retired' AND NEW.state <> 'retired'
     OR OLD.fixture <> NEW.fixture OR OLD.version_id <> NEW.version_id THEN
    RAISE EXCEPTION 'content version % cannot go from % to %', OLD.version_id, OLD.state, NEW.state;
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER content_versions_forward BEFORE UPDATE ON content_versions
  FOR EACH ROW EXECUTE FUNCTION content_versions_forward_only();

-- Fixture rows are marked where they live, and the flag is tied to the id prefix, so a row
-- cannot be one without the other. Build-time queries exclude fixture rows (B05 now; B10,
-- B15, B23 and B25 when they land). faculty_approved stays false on fixture rows.
ALTER TABLE concept_nodes ADD COLUMN fixture BOOLEAN NOT NULL DEFAULT false,
  ADD CONSTRAINT concept_nodes_fixture_prefix CHECK (fixture = (concept_id LIKE 'FIX.%'));
ALTER TABLE misconceptions ADD COLUMN fixture BOOLEAN NOT NULL DEFAULT false,
  ADD CONSTRAINT misconceptions_fixture_prefix CHECK (fixture = (misconception_id LIKE 'FIX.%'));
ALTER TABLE questions ADD COLUMN fixture BOOLEAN NOT NULL DEFAULT false,
  ADD CONSTRAINT questions_fixture_prefix CHECK (fixture = (left(question_id, 4) = 'FIX_'));
ALTER TABLE question_options ADD COLUMN fixture BOOLEAN NOT NULL DEFAULT false;
-- Probes carry their options and key, so a probe answer can be marked (B31).
ALTER TABLE diagnostic_probes ADD COLUMN fixture BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN options JSONB CHECK (options IS NULL OR jsonb_typeof(options) = 'array'),
  ADD COLUMN correct_label TEXT CHECK (correct_label ~ '^[A-D]$'),
  ADD COLUMN content_version TEXT REFERENCES content_versions(version_id),
  ADD CONSTRAINT diagnostic_probes_keyed CHECK ((options IS NULL) = (correct_label IS NULL));

-- Options and probes have serial ids, so their flag must match their parent's.
CREATE FUNCTION fixture_matches_parent() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_fixture BOOLEAN;
BEGIN
  IF TG_TABLE_NAME = 'question_options' THEN
    SELECT fixture INTO parent_fixture FROM questions WHERE question_id = NEW.question_id;
  ELSE
    SELECT fixture INTO parent_fixture FROM misconceptions WHERE misconception_id = NEW.misconception_id;
  END IF;
  IF NEW.fixture IS DISTINCT FROM coalesce(parent_fixture, false) THEN
    RAISE EXCEPTION '%: fixture must match its parent', TG_TABLE_NAME;
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER question_options_fixture BEFORE INSERT OR UPDATE ON question_options
  FOR EACH ROW EXECUTE FUNCTION fixture_matches_parent();
CREATE TRIGGER diagnostic_probes_fixture BEFORE INSERT OR UPDATE ON diagnostic_probes
  FOR EACH ROW EXECUTE FUNCTION fixture_matches_parent();

-- One precompiled card per wrong option, and one per numeric question (option_id NULL); the
-- runtime reads one row (C1). `card` is the full student-facing card, validated against the
-- Pydantic contract (kshitij.content.cards) before it is written.
CREATE TABLE diagnostic_cards (
  card_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  content_version   TEXT NOT NULL REFERENCES content_versions(version_id),
  question_id       TEXT NOT NULL REFERENCES questions(question_id),
  option_id         BIGINT REFERENCES question_options(option_id),
  card_type         TEXT NOT NULL CHECK (card_type IN ('misconception', 'execution_slip', 'concept_fallback')),
  concept_id        TEXT NOT NULL REFERENCES concept_nodes(concept_id),
  misconception_id  TEXT REFERENCES misconceptions(misconception_id),
  probe_id          BIGINT REFERENCES diagnostic_probes(probe_id),
  card              JSONB NOT NULL CHECK (jsonb_typeof(card) = 'object' AND card->>'card_type' = card_type),
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (content_version, question_id, option_id),
  CHECK (card_type = 'concept_fallback' OR option_id IS NOT NULL),
  CHECK ((card_type = 'misconception') = (misconception_id IS NOT NULL))
);
CREATE INDEX idx_diagnostic_cards_probe ON diagnostic_cards (probe_id) WHERE probe_id IS NOT NULL;

-- Cards change only while their version is a draft. A fixture version may be removed whole.
CREATE FUNCTION diagnostic_cards_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v content_versions;
BEGIN
  SELECT * INTO v FROM content_versions
    WHERE version_id = CASE WHEN TG_OP = 'DELETE' THEN OLD.content_version ELSE NEW.content_version END;
  IF v.state = 'draft' OR (TG_OP = 'DELETE' AND v.fixture) THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  RAISE EXCEPTION 'cards of % version % cannot change', v.state, v.version_id;
END
$$;
CREATE TRIGGER diagnostic_cards_frozen BEFORE INSERT OR UPDATE OR DELETE ON diagnostic_cards
  FOR EACH ROW EXECUTE FUNCTION diagnostic_cards_frozen();
