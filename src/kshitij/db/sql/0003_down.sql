-- Reverses 0003. Restoring NOT NULL fails if answers are still pending; that is intended,
-- because silently inventing answers would be worse than a failed downgrade.
DROP TABLE question_assets;
DROP TABLE extraction_runs;
DROP INDEX idx_questions_embedding;
ALTER TABLE questions        DROP COLUMN needs_review;
ALTER TABLE questions        DROP COLUMN answer_status;
ALTER TABLE question_options ALTER COLUMN is_correct     SET NOT NULL;
ALTER TABLE questions        ALTER COLUMN correct_answer SET NOT NULL;
DROP INDEX uq_questions_source;
ALTER TABLE question_options DROP COLUMN source_option_id;
ALTER TABLE questions        DROP COLUMN source_question_id;
