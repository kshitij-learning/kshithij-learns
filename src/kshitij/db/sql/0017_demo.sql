-- Baseline §3, §12 (B45): demo accounts. A demo student is marked, and only a demo student's
-- rows can be removed by the service (POST /v1/demo/reset, dev and staging only). The
-- service's login (studio_api_role) is otherwise bound by the same row-level security as
-- everyone: these policies let it see and delete demo students' rows, and nobody else's.

ALTER TABLE students ADD COLUMN demo BOOLEAN NOT NULL DEFAULT false;

CREATE POLICY demo_reset_read ON student_answers FOR SELECT TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_delete ON student_answers FOR DELETE TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_read ON student_gap_profiles FOR SELECT TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_delete ON student_gap_profiles FOR DELETE TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_read ON gap_evidence FOR SELECT TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_delete ON gap_evidence FOR DELETE TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_read ON probe_answers FOR SELECT TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_delete ON probe_answers FOR DELETE TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_read ON chapter_tests FOR SELECT TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_delete ON chapter_tests FOR DELETE TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_read ON tutor_conversations FOR SELECT TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
CREATE POLICY demo_reset_delete ON tutor_conversations FOR DELETE TO studio_api_role
  USING (student_id IN (SELECT student_id FROM students WHERE demo));
