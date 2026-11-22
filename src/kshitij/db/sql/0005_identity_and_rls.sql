-- Baseline §11 (B02): sign-in identity, roles, consents, and the student database role with
-- row-level security from doc 15 §5.1.

-- Login identity (Identity Platform uid) stays apart from the pseudonymous student_id, which
-- is the only identifier that reaches prompts, logs and model calls (§8).
ALTER TABLE students ADD COLUMN auth_uid TEXT UNIQUE;

-- Roles live in the database so every grant and revocation is audited (§8).
CREATE TABLE user_roles (
  grant_id    BIGSERIAL PRIMARY KEY,
  auth_uid    TEXT NOT NULL,
  role        TEXT NOT NULL CHECK (role IN ('student', 'faculty', 'ops', 'admin')),
  granted_by  TEXT NOT NULL,
  granted_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  revoked_by  TEXT,
  revoked_at  TIMESTAMPTZ,
  CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);
CREATE UNIQUE INDEX uq_user_roles_active ON user_roles (auth_uid, role) WHERE revoked_at IS NULL;

-- Consent records (D8). The consent flow, age gate and the list of kinds wait for D8.
CREATE TABLE consents (
  consent_id      BIGSERIAL PRIMARY KEY,
  student_id      UUID NOT NULL REFERENCES students(student_id),
  kind            TEXT NOT NULL,
  policy_version  TEXT NOT NULL,
  given_by        TEXT NOT NULL CHECK (given_by IN ('student', 'parent')),
  given_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  withdrawn_at    TIMESTAMPTZ
);
CREATE INDEX idx_consents_student ON consents (student_id);

-- A role is shared by every database on the server, so it is created only if missing and
-- the downgrade never drops it. Per-service login users are made members of it (B09).
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'student_api_role') THEN
    CREATE ROLE student_api_role NOLOGIN;
  END IF;
END
$$;

-- Doc 15 §5.1, corrected: its REVOKE also named content_review_comments, edit_log and
-- regeneration_queue, which exist in no schema, so the statement as written fails.
REVOKE ALL ON misconceptions, distractor_templates, diagnostic_probes, question_type_templates
  FROM student_api_role;

-- Own rows only. current_setting() without missing_ok raises when the setting was never made,
-- and '' is not a uuid, so a query outside a student transaction errors instead of leaking.
ALTER TABLE student_gap_profiles ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_gap_profile ON student_gap_profiles
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_writes_own_gap_profile ON student_gap_profiles
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);

ALTER TABLE student_answers ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_answers ON student_answers
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_writes_own_answers ON student_answers
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);

GRANT SELECT, INSERT ON student_gap_profiles, student_answers TO student_api_role;
-- Doc 15 omits this; without it no answer can be inserted (answer_id is a BIGSERIAL).
GRANT USAGE ON SEQUENCE student_answers_answer_id_seq TO student_api_role;
GRANT SELECT ON concept_factsheets, learning_objectives, exam_overlay_current TO student_api_role;

-- Sign-in lookups run before the student is known: column grants expose ids, never names.
GRANT SELECT (student_id, auth_uid) ON students TO student_api_role;
GRANT SELECT (auth_uid, role, revoked_at) ON user_roles TO student_api_role;
GRANT SELECT ON alembic_version TO student_api_role;
