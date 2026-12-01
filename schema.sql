
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, session TEXT NOT NULL,
    locator TEXT NOT NULL, timestamp TEXT NOT NULL, role TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('transcript','summary','spoken','attempt')),
    body TEXT NOT NULL, digest TEXT NOT NULL,
    UNIQUE(source, session, locator)
);
CREATE INDEX IF NOT EXISTS message_context ON messages(source, session, timestamp, id);
CREATE VIRTUAL TABLE IF NOT EXISTS message_fts USING fts5(body, tokenize='trigram');
CREATE TABLE IF NOT EXISTS evidence_events (
    id INTEGER PRIMARY KEY, recorded_at TEXT NOT NULL, operation TEXT NOT NULL,
    message_id INTEGER NOT NULL, record_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS evidence_no_update BEFORE UPDATE ON evidence_events
BEGIN SELECT RAISE(ABORT, 'evidence is append-only'); END;
CREATE TRIGGER IF NOT EXISTS evidence_no_delete BEFORE DELETE ON evidence_events
BEGIN SELECT RAISE(ABORT, 'evidence is append-only'); END;
CREATE TABLE IF NOT EXISTS cards (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    source_digest TEXT NOT NULL, extract TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS chunks (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    start INTEGER NOT NULL, text TEXT NOT NULL, digest TEXT NOT NULL,
    vector BLOB, model_id TEXT, PRIMARY KEY(message_id, start)
);
CREATE TABLE IF NOT EXISTS memory_policy (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    importance REAL NOT NULL DEFAULT 1 CHECK(importance BETWEEN 0 AND 5),
    pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)),
    half_life_days REAL NOT NULL DEFAULT 90 CHECK(half_life_days >= 1),
    pin_reason TEXT NOT NULL DEFAULT '', pin_marker TEXT NOT NULL DEFAULT ''
);
