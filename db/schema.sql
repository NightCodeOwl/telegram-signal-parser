CREATE TABLE IF NOT EXISTS raw_messages (
    msg_id     INTEGER PRIMARY KEY,
    datetime   TEXT    NOT NULL,
    text       TEXT,
    has_photo  INTEGER DEFAULT 0,
    classified TEXT    -- 'entry', 'tp', 'sl', 'management', NULL
);

CREATE TABLE IF NOT EXISTS signals (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id         INTEGER REFERENCES raw_messages(msg_id),
    datetime       TEXT    NOT NULL,
    instrument     TEXT    NOT NULL,
    direction      TEXT    NOT NULL,
    is_reentry     INTEGER DEFAULT 0,
    has_chart      INTEGER DEFAULT 0,
    status         TEXT    DEFAULT 'OPEN',
    max_tp_reached INTEGER DEFAULT 0,
    max_rr         REAL    DEFAULT 0,
    max_pips       INTEGER DEFAULT 0,
    closed_at      TEXT
);

CREATE TABLE IF NOT EXISTS tp_hits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id     INTEGER REFERENCES raw_messages(msg_id),
    signal_id  INTEGER REFERENCES signals(id),
    datetime   TEXT    NOT NULL,
    instrument TEXT,
    tp_level   INTEGER,
    price      REAL,
    rr         REAL,
    pips       INTEGER
);

CREATE TABLE IF NOT EXISTS sl_hits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id     INTEGER REFERENCES raw_messages(msg_id),
    signal_id  INTEGER REFERENCES signals(id),
    datetime   TEXT    NOT NULL,
    instrument TEXT
);

CREATE TABLE IF NOT EXISTS management_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id     INTEGER REFERENCES raw_messages(msg_id),
    signal_id  INTEGER REFERENCES signals(id),
    datetime   TEXT    NOT NULL,
    instrument TEXT,
    action     TEXT
);

CREATE INDEX IF NOT EXISTS idx_signals_status ON signals(status);
CREATE INDEX IF NOT EXISTS idx_signals_instrument ON signals(instrument);
CREATE INDEX IF NOT EXISTS idx_signals_datetime ON signals(datetime);
CREATE INDEX IF NOT EXISTS idx_tp_hits_signal ON tp_hits(signal_id);
CREATE INDEX IF NOT EXISTS idx_sl_hits_signal ON sl_hits(signal_id);

-- Audit log for the Claude fallback classifier (one row per API call)
CREATE TABLE IF NOT EXISTS llm_classifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id     INTEGER REFERENCES raw_messages(msg_id),
    created_at TEXT    NOT NULL,
    model      TEXT    NOT NULL,
    label      TEXT,
    confidence REAL,
    accepted   INTEGER NOT NULL,
    reason     TEXT,
    error      TEXT,
    raw_json   TEXT
);
