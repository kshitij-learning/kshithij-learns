-- Reverses 0005 in this database. student_api_role itself is kept: it is server-wide and
-- other databases may still use it.
REVOKE ALL ON alembic_version, user_roles, students, concept_factsheets, learning_objectives,
  exam_overlay_current, student_gap_profiles, student_answers FROM student_api_role;
REVOKE ALL ON SEQUENCE student_answers_answer_id_seq FROM student_api_role;
DROP POLICY student_writes_own_answers ON student_answers;
DROP POLICY student_sees_own_answers ON student_answers;
ALTER TABLE student_answers DISABLE ROW LEVEL SECURITY;
DROP POLICY student_writes_own_gap_profile ON student_gap_profiles;
DROP POLICY student_sees_own_gap_profile ON student_gap_profiles;
ALTER TABLE student_gap_profiles DISABLE ROW LEVEL SECURITY;
DROP TABLE consents;
DROP TABLE user_roles;
ALTER TABLE students DROP COLUMN auth_uid;
