-- Reverses 0014. The role membership granted in 0014 stays (roles are server-wide).
DROP TRIGGER student_answers_test_open ON student_answers;
DROP FUNCTION student_answers_test_open();
DROP INDEX uq_student_answers_test_question;
DROP INDEX idx_student_answers_recent;
ALTER TABLE student_answers DROP CONSTRAINT student_answers_one_answer,
  DROP COLUMN chapter_test_id, DROP COLUMN card_id, DROP COLUMN content_version,
  DROP COLUMN numeric_answer;
DROP TABLE chapter_test_questions;
DROP TABLE chapter_tests;
REVOKE SELECT ON questions, question_options, concept_nodes, content_versions, diagnostic_cards
  FROM student_api_role;
