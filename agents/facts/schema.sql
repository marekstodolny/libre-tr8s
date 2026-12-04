CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    kind TEXT,
    title TEXT,
    why TEXT,
    territory TEXT,
    role TEXT,
    provider TEXT,
    model TEXT,
    t3_thread_id TEXT,
    budget TEXT,
    tokens_in INTEGER,
    tokens_out INTEGER,
    cost REAL,
    created_by TEXT,
    created_at TEXT,
    status TEXT
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    subject TEXT,
    kind TEXT,
    body TEXT,
    evidence TEXT,
    confidence TEXT,
    fw_version TEXT,
    local_only INTEGER DEFAULT 0,
    tags TEXT,
    task_id TEXT REFERENCES tasks(id),
    author_role TEXT,
    author_provider TEXT,
    author_model TEXT,
    created_at TEXT,
    relates_to INTEGER,
    supersedes INTEGER
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY,
    title TEXT,
    why_interesting TEXT,
    cheapest_next_test TEXT,
    parent_lead INTEGER,
    source_fact INTEGER,
    status TEXT,
    claimed_by_task TEXT,
    priority INTEGER,
    hops INTEGER,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS tools (
    name TEXT PRIMARY KEY,
    path TEXT,
    usage TEXT,
    test_cmd TEXT,
    sha256 TEXT,
    author_task TEXT,
    uses INTEGER DEFAULT 0,
    status TEXT
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    fact_id INTEGER REFERENCES facts(id),
    verdict TEXT,
    reviewer_role TEXT,
    reviewer_model TEXT,
    reviewer_provider TEXT,
    note TEXT,
    at TEXT
);

-- Address -> meaning, as an append-only, NON-unique log of observations. One row per agent
-- claim about one address; disagreement is kept (it is signal, not noise). The single current
-- answer per (fw_version, address) is derived on read by consensus, never stored -- so a later
-- wrong claim cannot overwrite an earlier right one. Firmware-derived: this table stays in the
-- gitignored DB, never committed.
CREATE TABLE IF NOT EXISTS symbol_observations (
    id INTEGER PRIMARY KEY,
    fw_version TEXT,
    address INTEGER,
    name TEXT,
    kind TEXT,
    purpose TEXT,
    confidence TEXT,
    evidence TEXT,
    note TEXT,
    task_id TEXT REFERENCES tasks(id),
    author_role TEXT,
    author_provider TEXT,
    author_model TEXT,
    created_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_symobs_addr ON symbol_observations(fw_version, address);

CREATE INDEX IF NOT EXISTS idx_facts_subject ON facts(subject);

-- External-content FTS over facts; kept in sync by the triggers below.
-- (Hex-address tokens tokenize as whole words under unicode61; a trigram index could be added later.)
CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
    subject, body, evidence, tags,
    content='facts', content_rowid='id', tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
    INSERT INTO facts_fts(rowid, subject, body, evidence, tags)
    VALUES (new.id, new.subject, new.body, new.evidence, new.tags);
END;

CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, subject, body, evidence, tags)
    VALUES ('delete', old.id, old.subject, old.body, old.evidence, old.tags);
END;

CREATE TRIGGER IF NOT EXISTS facts_au AFTER UPDATE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, subject, body, evidence, tags)
    VALUES ('delete', old.id, old.subject, old.body, old.evidence, old.tags);
    INSERT INTO facts_fts(rowid, subject, body, evidence, tags)
    VALUES (new.id, new.subject, new.body, new.evidence, new.tags);
END;
