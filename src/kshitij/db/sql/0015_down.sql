-- Reverses 0015.
REVOKE SELECT ON misconception_concept_links FROM student_api_role;
REVOKE UPDATE (posterior_alpha, posterior_beta, total_attempts, confirmed_gap, last_updated,
  clear_streak) ON student_gap_profiles FROM student_api_role;
DROP POLICY student_updates_own_gap_profile ON student_gap_profiles;
DROP TABLE gap_evidence;
DROP TABLE probe_answers;
ALTER TABLE student_gap_profiles DROP CONSTRAINT student_gap_profiles_positive,
  DROP COLUMN clear_streak,
  ALTER COLUMN posterior_alpha DROP NOT NULL, ALTER COLUMN posterior_alpha DROP DEFAULT,
  ALTER COLUMN posterior_beta DROP NOT NULL, ALTER COLUMN posterior_beta DROP DEFAULT;
