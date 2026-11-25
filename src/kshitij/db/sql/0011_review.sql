-- Baseline §6.2, §9.2, §11 (B08): the generic human-review queue and its audit trail.
--
-- A review item is one staged draft waiting for faculty. It may decide one layer_status row
-- (layer + scope), which approval or rejection then sets. Nothing here is granted to the
-- runtime role (student_api_role): staged content stays invisible to it (§8).
CREATE TABLE review_items (
  item_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  kind          TEXT NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_]*$'),
  subject       TEXT NOT NULL,
  layer         TEXT,
  scope_type    TEXT CHECK (scope_type IN ('node', 'subject')),
  scope_id      TEXT,
  concept_id    TEXT,
  entity_type   TEXT NOT NULL,
  entity_id     TEXT NOT NULL,
  draft         JSONB NOT NULL CHECK (jsonb_typeof(draft) = 'object'),
  source_ref    JSONB,
  flags         JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(flags) = 'array'),
  final         JSONB CHECK (final IS NULL OR jsonb_typeof(final) = 'object'),
  state         TEXT NOT NULL DEFAULT 'pending'
                  CHECK (state IN ('pending', 'approved', 'edited', 'rejected')),
  version       INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
  submitted_by  TEXT NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  decided_by    TEXT,
  decided_at    TIMESTAMPTZ,
  -- A layer is decided for exactly one scope, or the item decides no layer at all.
  CHECK ((layer IS NULL) = (scope_type IS NULL) AND (scope_type IS NULL) = (scope_id IS NULL)),
  -- Decided items carry who and when; approved and edited ones carry the final payload.
  CHECK ((state = 'pending') = (decided_at IS NULL) AND (decided_at IS NULL) = (decided_by IS NULL)),
  CHECK ((state IN ('approved', 'edited')) = (final IS NOT NULL))
);
-- One open draft per entity and kind: a regenerated draft waits for the old one's decision.
CREATE UNIQUE INDEX uq_review_items_open ON review_items (kind, entity_type, entity_id)
  WHERE state = 'pending';
CREATE INDEX idx_review_items_queue ON review_items (state, kind, subject, layer, created_at);
CREATE INDEX idx_review_items_concept ON review_items (concept_id) WHERE concept_id IS NOT NULL;

-- Who did what to which version, with the edit's JSON Patch (RFC 6902) and a reject's code
-- and reason.
CREATE TABLE review_actions (
  action_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  item_id      UUID NOT NULL REFERENCES review_items(item_id),
  action       TEXT NOT NULL CHECK (action IN ('approve', 'edit', 'reject')),
  version      INTEGER NOT NULL,
  actor        TEXT NOT NULL,
  diff         JSONB CHECK (diff IS NULL OR jsonb_typeof(diff) = 'array'),
  reason       TEXT,
  -- The fixed reject codes (baseline v0.13); adding one is a migration and a baseline change.
  reason_code  TEXT CHECK (reason_code IN ('factually_wrong', 'off_syllabus', 'wrong_concept',
                 'source_mismatch', 'duplicate', 'unclear_wording', 'incomplete', 'other')),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (item_id, version),
  CHECK ((action = 'edit') = (diff IS NOT NULL)),
  CHECK (action <> 'reject' OR length(btrim(reason)) > 0),
  CHECK ((action = 'reject') = (reason_code IS NOT NULL))
);
CREATE INDEX idx_review_actions_actor_time ON review_actions (actor, created_at);

CREATE FUNCTION review_actions_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'review_actions is append-only: the audit trail is never rewritten';
END
$$;
CREATE TRIGGER review_actions_no_update_or_delete BEFORE UPDATE OR DELETE ON review_actions
  FOR EACH ROW EXECUTE FUNCTION review_actions_append_only();
CREATE TRIGGER review_actions_no_truncate BEFORE TRUNCATE ON review_actions
  FOR EACH STATEMENT EXECUTE FUNCTION review_actions_append_only();

REVOKE ALL ON review_items, review_actions FROM student_api_role;
