-- Baseline §6.3, §9.2, §11, §12 (B32): tutor conversations, their messages and tool steps,
-- and LangGraph's checkpoint tables. The tutor's own tables are written as
-- student_api_role inside the student's transaction, so row-level security keeps each
-- conversation to its student. The checkpoint tables belong to the chat service's login
-- (studio_api_role, through 0012's default privileges); a thread id is a conversation id the
-- service has already checked belongs to the student.

CREATE TABLE tutor_conversations (
  conversation_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  student_id       UUID NOT NULL REFERENCES students(student_id),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_tutor_conversations_student ON tutor_conversations (student_id, updated_at);

-- What the student saw: their message and the tutor's reply, how it ended, and what it cost.
CREATE TABLE tutor_messages (
  message_id       BIGSERIAL PRIMARY KEY,
  conversation_id  UUID NOT NULL REFERENCES tutor_conversations(conversation_id) ON DELETE CASCADE,
  student_id       UUID NOT NULL REFERENCES students(student_id),
  role             TEXT NOT NULL CHECK (role IN ('student', 'tutor')),
  text             TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 4000),
  citations        JSONB NOT NULL DEFAULT '[]',
  -- For a tutor reply: answered, or which guard or cap stopped it.
  outcome          TEXT CHECK (outcome IN ('answered', 'declined', 'blocked', 'limit', 'budget',
                                           'fallback')),
  cost_usd         NUMERIC(12, 6),
  latency_ms       INT,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((role = 'tutor') = (outcome IS NOT NULL))
);
CREATE INDEX idx_tutor_messages_conversation ON tutor_messages (conversation_id, message_id);
CREATE INDEX idx_tutor_messages_today ON tutor_messages (student_id, created_at) WHERE role = 'student';

-- §9.2 tutor_step: each tool the tutor called for a message, its arguments (ids and short
-- queries only), and the ids it returned.
CREATE TABLE tutor_steps (
  step_id          BIGSERIAL PRIMARY KEY,
  message_id       BIGINT NOT NULL REFERENCES tutor_messages(message_id) ON DELETE CASCADE,
  student_id       UUID NOT NULL REFERENCES students(student_id),
  step             INT NOT NULL CHECK (step BETWEEN 1 AND 8),
  tool             TEXT NOT NULL,
  arguments        JSONB NOT NULL DEFAULT '{}',
  result_ids       JSONB NOT NULL DEFAULT '[]',
  latency_ms       INT NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_tutor_steps_message ON tutor_steps (message_id);

ALTER TABLE tutor_conversations ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_conversations ON tutor_conversations
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_starts_own_conversations ON tutor_conversations
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_touches_own_conversations ON tutor_conversations
  FOR UPDATE USING (student_id = current_setting('app.current_student_id')::uuid)
  WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);
ALTER TABLE tutor_messages ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_tutor_messages ON tutor_messages
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_writes_own_tutor_messages ON tutor_messages
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid
    AND EXISTS (SELECT 1 FROM tutor_conversations c WHERE c.conversation_id = tutor_messages.conversation_id));
ALTER TABLE tutor_steps ENABLE ROW LEVEL SECURITY;
CREATE POLICY student_sees_own_tutor_steps ON tutor_steps
  FOR SELECT USING (student_id = current_setting('app.current_student_id')::uuid);
CREATE POLICY student_writes_own_tutor_steps ON tutor_steps
  FOR INSERT WITH CHECK (student_id = current_setting('app.current_student_id')::uuid);

GRANT SELECT, INSERT ON tutor_conversations, tutor_messages, tutor_steps TO student_api_role;
GRANT UPDATE (updated_at) ON tutor_conversations TO student_api_role;
GRANT USAGE ON SEQUENCE tutor_messages_message_id_seq, tutor_steps_step_id_seq TO student_api_role;

-- LangGraph's Postgres checkpointer (langgraph-checkpoint-postgres 3.2), created here rather
-- than by its setup() at run time, so the service needs no schema rights. The tables are
-- its own names; checkpoint_migrations records them as applied.
CREATE TABLE checkpoint_migrations (v INTEGER PRIMARY KEY);
CREATE TABLE checkpoints (
  thread_id TEXT NOT NULL,
  checkpoint_ns TEXT NOT NULL DEFAULT '',
  checkpoint_id TEXT NOT NULL,
  parent_checkpoint_id TEXT,
  type TEXT,
  checkpoint JSONB NOT NULL,
  metadata JSONB NOT NULL DEFAULT '{}',
  PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE TABLE checkpoint_blobs (
  thread_id TEXT NOT NULL,
  checkpoint_ns TEXT NOT NULL DEFAULT '',
  channel TEXT NOT NULL,
  version TEXT NOT NULL,
  type TEXT NOT NULL,
  blob BYTEA,
  PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);
CREATE TABLE checkpoint_writes (
  thread_id TEXT NOT NULL,
  checkpoint_ns TEXT NOT NULL DEFAULT '',
  checkpoint_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  channel TEXT NOT NULL,
  type TEXT,
  blob BYTEA NOT NULL,
  task_path TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX checkpoints_thread_id_idx ON checkpoints (thread_id);
CREATE INDEX checkpoint_blobs_thread_id_idx ON checkpoint_blobs (thread_id);
CREATE INDEX checkpoint_writes_thread_id_idx ON checkpoint_writes (thread_id);
INSERT INTO checkpoint_migrations (v) SELECT generate_series(0, 9);
