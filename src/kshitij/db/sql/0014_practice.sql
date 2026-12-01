-- Baseline §4.2, §8, §12 (B30): practice, answers and the chapter test. The runtime reads
-- content and writes answers as student_api_role (SET LOCAL ROLE inside a student
-- transaction), so the grants and row-level security below are what keep student A out of
-- student B's rows, not only the API (B30 decision 1).

-- Today one login serves every route (B09). It may switch to the student role; a dedicated
-- runtime login replaces this with the runtime/chat/studio split. Roles are shared by every
-- database on the server, so the downgrade leaves the membership in place (as 0005 does).
GRANT student_api_role TO studio_api_role;

-- Published content the runtime serves. The answer key is readable, but no response model
-- carries it before the answer is marked (decision 1; tested).
GRANT SELECT ON questions, question_options, concept_nodes, content_versions, diagnostic_cards
  TO student_api_role;

-- A chapter test: questions drawn from the covered questions under one chapter in one
-- content version (decision 3). Cards and scores are withheld until it is finished.
CREATE TABLE chapter_tests (
  test_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id       UUID NOT NULL REFERENCES students(student_id),
  chapter_id       TEXT NOT NULL REFERENCES concept_nodes(concept_id),
  content_version  TEXT NOT NULL REFERENCES content_versions(version_id),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at      TIMESTAMPTZ
);
CREATE INDEX idx_chapter_tests_student ON chapter_tests (student_id, created_at);

CREATE TABLE chapter_test_questions (
  test_id      UUID NOT NULL REFERENCES chapter_tests(test_id) ON DELETE CASCADE,
  position     INT NOT NULL CHECK (position BETWEEN 1 AND 30),
  question_id  TEXT NOT NULL REFERENCES questions(question_id),
  PRIMARY KEY (test_id, position),
  UNIQUE (test_id, question_id)
);

-- What was answered, against which content, and which card was shown, so a report can be
-- read back exactly (GET /v1/reports/{answer_id}).
ALTER TABLE student_answers
  ADD COLUMN numeric_answer   TEXT CHECK (numeric_answer ~ '^-?[0-9]{1,12}(\.[0-9]{1,6})?$'),
  ADD COLUMN content_version  TEXT REFERENCES content_versions(version_id),
  ADD COLUMN card_id          UUID REFERENCES diagnostic_cards(card_id),
  ADD COLUMN chapter_test_id  UUID REFERENCES chapter_tests(test_id),
  ADD CONSTRAINT student_answers_one_answer CHECK (numeric_answer IS NULL OR chosen_option_id IS NULL);
CREATE INDEX idx_student_answers_recent ON student_answers (student_id, question_id, answered_at);
-- One answer per question in a test.
CREATE UNIQUE INDEX uq_student_answers_test_question ON student_answers (chapter_test_id, question_id)
  WHERE chapter_test_id IS NOT NULL;

-- A test answer must belong to the student's own open test, name one of its questions and
-- use its content version. FOR SHARE makes a concurrent finish wait, and vice versa.
CREATE FUNCTION student_answers_test_open() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE t chapter_tests;
BEGIN
  IF NEW.chapter_test_id IS NULL THEN
    RETURN NEW;
  END IF;
  SELECT * INTO t FROM chapter_tests WHERE test_id = NEW.chapter_test_id FOR SHARE;
  IF NOT FOUND OR t.student_id <> NEW.student_id THEN
    RAISE EXCEPTION 'chapter test % not found', NEW.chapter_test_id;
  END IF;
  IF t.finished_at IS NOT NULL THEN
    RAISE EXCEPTION 'chapter test % is finished', NEW.chapter_test_id;
  END IF;
  IF NEW.content_version IS DISTINCT FROM t.content_version OR NOT EXISTS (
       SELECT 1 FROM chapter_test_questions
       WHERE test_id = NEW.chapter_test_id AND question_id = NEW.question_id) THEN
    RAISE EXCEPTION 'question % is not in chapter test %', NEW.question_id, NEW.chapter_test_id;
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER student_answers_test_open BEFORE INSERT ON student_answers
  FOR EACH ROW EXECUTE FUNCTION student_answers_test_open();

-- Own rows only, as for answers and gap profiles (0005).
ALTER TABLE chapter_tests ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_tests ON chapter_tests
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_starts_own_tests ON chapter_tests
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_finishes_own_tests ON chapter_tests
  FOR UPDATE USING (student_id = current_setting('app.current_student_id')::uuid)
  WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);

-- A test's questions are visible exactly when the test is (the subquery runs under the
-- policies above).
ALTER TABLE chapter_test_questions ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_test_questions ON chapter_test_questions
  FOR SELECT USING (EXISTS (SELECT 1 FROM chapter_tests t WHERE t.test_id = chapter_test_questions.test_id));
CREATE POLICY student_adds_own_test_questions ON chapter_test_questions
  FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM chapter_tests t WHERE t.test_id = chapter_test_questions.test_id));

GRANT SELECT, INSERT ON chapter_tests, chapter_test_questions TO student_api_role;
-- Finishing is the only change a student makes to a test.
GRANT UPDATE (finished_at) ON chapter_tests TO student_api_role;
