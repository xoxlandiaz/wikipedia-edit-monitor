-- Wikipedia Edit Behaviour Monitor: assessed collection database (SQLite).
-- Times are Unix seconds (UTC, REAL). Editor identifiers are HMAC-SHA256 pseudonyms;
-- no raw user names, IP addresses or comment text are stored.

CREATE TABLE IF NOT EXISTS collection_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wikis (
    wiki     TEXT PRIMARY KEY,
    language TEXT NOT NULL,
    api_url  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_sessions (
    session_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at         REAL NOT NULL,
    ended_at           REAL,
    last_heartbeat_at  REAL,
    end_reason         TEXT,
    code_version       TEXT NOT NULL,
    -- stream resume position (Last-Event-ID); never used to identify edits
    last_event_id      TEXT,
    last_event_meta_ts REAL,
    events_seen        INTEGER NOT NULL DEFAULT 0,
    events_matched     INTEGER NOT NULL DEFAULT 0,
    events_stored      INTEGER NOT NULL DEFAULT 0,
    duplicates         INTEGER NOT NULL DEFAULT 0,
    quarantined        INTEGER NOT NULL DEFAULT 0,
    dropped_pre_start  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stream_connections (
    connection_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL REFERENCES collection_sessions(session_id),
    connected_at    REAL NOT NULL,
    disconnected_at REAL,
    resume_mode     TEXT NOT NULL CHECK (resume_mode IN ('last_event_id', 'since_start')),
    end_reason      TEXT,
    events_seen     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS collection_gaps (
    gap_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES collection_sessions(session_id),
    kind         TEXT NOT NULL CHECK (kind IN ('collector_downtime', 'stream_data_gap')),
    gap_start_ts REAL NOT NULL,
    gap_end_ts   REAL NOT NULL,
    seconds      REAL NOT NULL,
    detected_at  REAL NOT NULL,
    note         TEXT
);

-- recentchange events carry the title but no page ID; page_id is filled from the
-- MediaWiki API response at the label check.
CREATE TABLE IF NOT EXISTS pages (
    page_key      INTEGER PRIMARY KEY AUTOINCREMENT,
    wiki          TEXT NOT NULL REFERENCES wikis(wiki),
    title         TEXT NOT NULL,
    page_id       INTEGER,
    first_seen_ts REAL NOT NULL,
    UNIQUE (wiki, title)
);

CREATE TABLE IF NOT EXISTS editors (
    wiki            TEXT NOT NULL REFERENCES wikis(wiki),
    editor_id       TEXT NOT NULL,
    category        TEXT NOT NULL
                    CHECK (category IN ('pending', 'permanent', 'temporary', 'ip', 'unknown')),
    category_reason TEXT,
    groups_bot      INTEGER CHECK (groups_bot IN (0, 1)),
    first_seen_ts   REAL NOT NULL,
    resolved_at     REAL,
    PRIMARY KEY (wiki, editor_id)
);

CREATE TABLE IF NOT EXISTS edits (
    wiki          TEXT NOT NULL REFERENCES wikis(wiki),
    rev_id        INTEGER NOT NULL CHECK (rev_id > 0),
    old_rev_id    INTEGER,
    page_key      INTEGER NOT NULL REFERENCES pages(page_key),
    page_id       INTEGER,                   -- from the API at the label check
    editor_id     TEXT NOT NULL,
    event_id      TEXT NOT NULL UNIQUE,      -- stream event identifier (meta.id)
    edit_type     TEXT NOT NULL CHECK (edit_type IN ('edit', 'new')),
    event_ts      REAL NOT NULL,             -- edit time from the event
    meta_dt_ts    REAL NOT NULL,             -- stream emission time
    received_ts   REAL NOT NULL,             -- receipt time t_r at the collector
    session_id    INTEGER NOT NULL REFERENCES collection_sessions(session_id),
    bot_flag      INTEGER NOT NULL CHECK (bot_flag IN (0, 1)),
    minor         INTEGER NOT NULL CHECK (minor IN (0, 1)),
    patrolled     INTEGER CHECK (patrolled IN (0, 1)),
    len_old       INTEGER,
    len_new       INTEGER,
    comment_empty INTEGER NOT NULL CHECK (comment_empty IN (0, 1)),
    PRIMARY KEY (wiki, rev_id),
    FOREIGN KEY (wiki, editor_id) REFERENCES editors(wiki, editor_id)
);
CREATE INDEX IF NOT EXISTS edits_wiki_event_ts ON edits(wiki, event_ts);
CREATE INDEX IF NOT EXISTS edits_editor_received ON edits(wiki, editor_id, received_ts);
CREATE INDEX IF NOT EXISTS edits_received ON edits(received_ts);
CREATE INDEX IF NOT EXISTS edits_page ON edits(page_key);

-- Edits waiting for their single label check.
CREATE TABLE IF NOT EXISTS label_queue (
    wiki            TEXT NOT NULL,
    rev_id          INTEGER NOT NULL,
    event_ts        REAL NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL,
    last_error      TEXT,
    PRIMARY KEY (wiki, rev_id),
    FOREIGN KEY (wiki, rev_id) REFERENCES edits(wiki, rev_id)
);
CREATE INDEX IF NOT EXISTS label_queue_due ON label_queue(wiki, next_attempt_at);
CREATE INDEX IF NOT EXISTS label_queue_event_ts ON label_queue(event_ts);

-- Label = tag observed at the first successful check between 48 and 54 hours. Frozen once written.
CREATE TABLE IF NOT EXISTS edit_labels (
    wiki              TEXT NOT NULL,
    rev_id            INTEGER NOT NULL,
    state             TEXT NOT NULL CHECK (state IN ('tag_observed', 'tag_not_observed', 'unknown')),
    reason            TEXT,
    checked_at        REAL NOT NULL,
    observation_age_s REAL,
    attempts          INTEGER NOT NULL,
    PRIMARY KEY (wiki, rev_id),
    FOREIGN KEY (wiki, rev_id) REFERENCES edits(wiki, rev_id),
    CHECK (state = 'unknown' OR (observation_age_s >= 172800 AND observation_age_s <= 194400))
);
CREATE INDEX IF NOT EXISTS edit_labels_checked ON edit_labels(checked_at);
CREATE TRIGGER IF NOT EXISTS edit_labels_no_update BEFORE UPDATE ON edit_labels
BEGIN SELECT RAISE(ABORT, 'edit_labels are frozen'); END;
CREATE TRIGGER IF NOT EXISTS edit_labels_no_delete BEFORE DELETE ON edit_labels
BEGIN SELECT RAISE(ABORT, 'edit_labels are frozen'); END;

-- Filled later by the modelling stage: when each model became available, and receipt-time scores.
CREATE TABLE IF NOT EXISTS models (
    model_version TEXT PRIMARY KEY,
    wiki          TEXT NOT NULL REFERENCES wikis(wiki),
    fitted_at     REAL NOT NULL,
    available_at  REAL NOT NULL,
    train_end_ts  REAL NOT NULL,
    notes         TEXT
);

CREATE TABLE IF NOT EXISTS edit_scores (
    wiki          TEXT NOT NULL,
    rev_id        INTEGER NOT NULL,
    model_version TEXT NOT NULL REFERENCES models(model_version),
    score         REAL NOT NULL,
    scored_at     REAL NOT NULL,
    PRIMARY KEY (wiki, rev_id, model_version),
    FOREIGN KEY (wiki, rev_id) REFERENCES edits(wiki, rev_id)
);

CREATE TABLE IF NOT EXISTS quarantine (
    quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    INTEGER NOT NULL REFERENCES collection_sessions(session_id),
    received_ts   REAL NOT NULL,
    event_id      TEXT,
    wiki          TEXT,
    rev_id        INTEGER,
    reason        TEXT NOT NULL
);

-- Patroller judgements: never merged into edit_labels, never used for training.
CREATE TABLE IF NOT EXISTS patroller_judgements (
    judgement_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    wiki              TEXT NOT NULL,
    rev_id            INTEGER NOT NULL,
    judgement         TEXT NOT NULL CHECK (judgement IN ('harmful', 'not_harmful', 'unsure')),
    judged_at         REAL NOT NULL,
    session_pseudonym TEXT NOT NULL,
    FOREIGN KEY (wiki, rev_id) REFERENCES edits(wiki, rev_id)
);

CREATE VIEW IF NOT EXISTS v_edits AS
SELECT e.*, ed.category AS editor_category,
       CASE WHEN e.bot_flag = 1 OR ed.groups_bot = 1 THEN 1 ELSE 0 END AS is_bot
FROM edits e JOIN editors ed ON ed.wiki = e.wiki AND ed.editor_id = e.editor_id;

CREATE VIEW IF NOT EXISTS v_daily_collection AS
SELECT e.wiki, date(e.event_ts, 'unixepoch') AS day, COUNT(*) AS edits,
       SUM(l.state = 'tag_observed') AS tag_observed,
       SUM(l.state = 'tag_not_observed') AS tag_not_observed,
       SUM(l.state = 'unknown') AS unknown,
       SUM(l.state IS NULL) AS not_yet_checked
FROM edits e LEFT JOIN edit_labels l ON l.wiki = e.wiki AND l.rev_id = e.rev_id
GROUP BY e.wiki, day;
