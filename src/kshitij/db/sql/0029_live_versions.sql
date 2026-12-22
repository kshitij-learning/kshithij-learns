-- B48: which release of each chapter students are served, in the database instead of the
-- Terraform pin (KSHITIJ_CONTENT_VERSION). One append-only row per change: the newest row of a
-- chapter says what is live, and the rows together are the audit of who changed what and when.
CREATE TABLE live_changes (
  change_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  chapter_id   TEXT NOT NULL REFERENCES concept_nodes(concept_id),
  version_id   TEXT REFERENCES content_versions(version_id),   -- NULL: taken offline
  previous_id  TEXT REFERENCES content_versions(version_id),   -- NULL: nothing was live
  changed_by   TEXT NOT NULL,
  changed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (version_id IS DISTINCT FROM previous_id)
);
CREATE INDEX idx_live_changes_chapter ON live_changes (chapter_id, change_id DESC);

-- Only a published release of that very chapter goes live, whatever the caller checks. A
-- fixture version has no scope, so it never can.
CREATE FUNCTION live_changes_published_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.version_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM content_versions WHERE version_id = NEW.version_id
      AND state = 'published' AND NOT fixture AND scope_id = NEW.chapter_id
  ) THEN
    RAISE EXCEPTION '% is not a published release of %', NEW.version_id, NEW.chapter_id;
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER live_changes_published BEFORE INSERT ON live_changes
  FOR EACH ROW EXECUTE FUNCTION live_changes_published_only();

CREATE FUNCTION live_changes_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'live_changes is append-only: record a new change instead';
END
$$;
CREATE TRIGGER live_changes_no_update_or_delete BEFORE UPDATE OR DELETE ON live_changes
  FOR EACH ROW EXECUTE FUNCTION live_changes_append_only();
CREATE TRIGGER live_changes_no_truncate BEFORE TRUNCATE ON live_changes
  FOR EACH STATEMENT EXECUTE FUNCTION live_changes_append_only();
