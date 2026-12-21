CREATE TABLE IF NOT EXISTS safeqa.session_turns (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    turn_no BIGINT NOT NULL,
    source_message_id TEXT NOT NULL,
    turn_json TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, turn_no),
    UNIQUE (user_id, session_id, source_message_id)
);

GRANT SELECT, INSERT ON TABLE safeqa.session_turns TO agents_user;
