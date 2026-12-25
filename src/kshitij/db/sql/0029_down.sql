-- Drops the history of what was live; the runtime falls back to KSHITIJ_CONTENT_VERSION.
DROP TABLE live_changes;
DROP FUNCTION live_changes_published_only();
DROP FUNCTION live_changes_append_only();
