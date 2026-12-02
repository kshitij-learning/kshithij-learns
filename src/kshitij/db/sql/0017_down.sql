-- Reverses 0017.
DROP POLICY demo_reset_read ON student_answers;
DROP POLICY demo_reset_delete ON student_answers;
DROP POLICY demo_reset_read ON student_gap_profiles;
DROP POLICY demo_reset_delete ON student_gap_profiles;
DROP POLICY demo_reset_read ON gap_evidence;
DROP POLICY demo_reset_delete ON gap_evidence;
DROP POLICY demo_reset_read ON probe_answers;
DROP POLICY demo_reset_delete ON probe_answers;
DROP POLICY demo_reset_read ON chapter_tests;
DROP POLICY demo_reset_delete ON chapter_tests;
DROP POLICY demo_reset_read ON tutor_conversations;
DROP POLICY demo_reset_delete ON tutor_conversations;
ALTER TABLE students DROP COLUMN demo;
