PRAGMA journal_mode = WAL;
BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS tenants (
    tenant TEXT PRIMARY KEY,
    revision INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS accounts (
    tenant TEXT NOT NULL REFERENCES tenants,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'reader')),
    token_hash TEXT NOT NULL UNIQUE,
    PRIMARY KEY (tenant, name)
);

-- The latest version is authoritative. Deleting a document appends a tombstone.
CREATE TABLE IF NOT EXISTS versions (
    tenant TEXT NOT NULL REFERENCES tenants,
    key TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    collection TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    digest TEXT NOT NULL,
    author TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('publish', 'restore', 'delete')),
    restored_from INTEGER,
    created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (tenant, key, version)
);
CREATE TABLE IF NOT EXISTS heads (
    tenant TEXT NOT NULL,
    key TEXT NOT NULL,
    version INTEGER NOT NULL,
    PRIMARY KEY (tenant, key),
    FOREIGN KEY (tenant, key, version) REFERENCES versions
);
CREATE TABLE IF NOT EXISTS grants (
    tenant TEXT NOT NULL,
    key TEXT NOT NULL,
    version INTEGER NOT NULL,
    reader TEXT NOT NULL,
    PRIMARY KEY (tenant, key, version, reader),
    FOREIGN KEY (tenant, key, version) REFERENCES versions
);
CREATE TABLE IF NOT EXISTS chunks (
    tenant TEXT NOT NULL,
    key TEXT NOT NULL,
    version INTEGER NOT NULL,
    ordinal INTEGER NOT NULL,
    start INTEGER NOT NULL,
    end INTEGER NOT NULL CHECK (end > start),
    heading TEXT NOT NULL,
    terms TEXT NOT NULL,
    vector TEXT NOT NULL,
    model TEXT NOT NULL,
    PRIMARY KEY (tenant, key, version, ordinal),
    FOREIGN KEY (tenant, key, version) REFERENCES versions
);
CREATE TABLE IF NOT EXISTS traces (
    id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    ms REAL NOT NULL,
    hits INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    FOREIGN KEY (tenant, name) REFERENCES accounts
);
CREATE INDEX IF NOT EXISTS traces_by_user ON traces(tenant, name, created DESC);
PRAGMA user_version = 1;
PRAGMA application_id = 0x45524147;
COMMIT;
