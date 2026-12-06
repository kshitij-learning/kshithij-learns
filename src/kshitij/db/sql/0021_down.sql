DROP TABLE concept_mappings;
DROP TABLE question_duplicates;
CREATE INDEX idx_questions_dedup ON questions(substring(question_text,1,80));
DROP INDEX idx_questions_text_hash;
ALTER TABLE questions DROP COLUMN text_hash, DROP COLUMN answer_key_version;
DROP TABLE answer_keys;
