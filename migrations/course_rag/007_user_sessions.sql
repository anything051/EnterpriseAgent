BEGIN;
ALTER TABLE course_rag.courses ADD COLUMN IF NOT EXISTS owner_id text;
CREATE INDEX IF NOT EXISTS courses_owner_idx
    ON course_rag.courses (app_id, owner_id, title, id);

CREATE TABLE IF NOT EXISTS course_rag.sessions (
    session_id uuid PRIMARY KEY,
    app_id text NOT NULL,
    course_id uuid NOT NULL REFERENCES course_rag.courses (id),
    owner_id text NOT NULL,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS course_sessions_owner_idx
    ON course_rag.sessions (app_id, owner_id, updated_at DESC, session_id DESC);
CREATE INDEX IF NOT EXISTS course_sessions_course_idx
    ON course_rag.sessions (app_id, course_id, owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS course_rag.messages (
    message_id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES course_rag.sessions (session_id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL CHECK (char_length(content) BETWEEN 1 AND 20000),
    answer jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS course_messages_session_idx
    ON course_rag.messages (session_id, created_at, message_id);

GRANT SELECT, INSERT, UPDATE ON course_rag.sessions TO rag_app;
GRANT SELECT, INSERT ON course_rag.messages TO rag_app;
COMMIT;
