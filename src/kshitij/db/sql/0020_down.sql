-- Reverses 0020.
DROP POLICY studio_builds_options ON question_options;
DROP POLICY students_see_served_options ON question_options;
ALTER TABLE question_options DISABLE ROW LEVEL SECURITY;
DROP POLICY studio_builds_questions ON questions;
DROP POLICY students_see_served_questions ON questions;
ALTER TABLE questions DISABLE ROW LEVEL SECURITY;
ALTER TABLE question_assets DROP COLUMN box;
ALTER TABLE question_options DROP COLUMN position;
ALTER TABLE questions DROP COLUMN updated_at, DROP COLUMN transcribed_by, DROP COLUMN status;
DROP TABLE paper_pages;
DROP SCHEMA source CASCADE;
