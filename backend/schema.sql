CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS service_identity (
    id INTEGER PRIMARY KEY CHECK(id=1), signing_key BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS warehouse_changes (
    revision INTEGER PRIMARY KEY, warehouse INTEGER NOT NULL, changed_at INTEGER NOT NULL,
    entity TEXT NOT NULL, action TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS changes_by_warehouse ON warehouse_changes(warehouse,revision);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    account INTEGER NOT NULL REFERENCES accounts(id),
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS warehouses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    account INTEGER NOT NULL REFERENCES accounts(id),
    role TEXT NOT NULL CHECK(role IN ('owner', 'editor', 'reader')),
    PRIMARY KEY(warehouse, account)
);
CREATE UNIQUE INDEX IF NOT EXISTS warehouse_owner ON members(warehouse) WHERE role = 'owner';
CREATE TABLE IF NOT EXISTS warehouse_managers (
    warehouse INTEGER NOT NULL,
    account INTEGER NOT NULL,
    PRIMARY KEY (warehouse, account),
    FOREIGN KEY (warehouse, account) REFERENCES members(warehouse, account) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS warehouse_blacklist (
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    account INTEGER NOT NULL REFERENCES accounts(id),
    PRIMARY KEY (warehouse, account)
);
CREATE TABLE IF NOT EXISTS invite_attempts (
    scope TEXT NOT NULL,
    attempted INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS invite_attempts_scope ON invite_attempts(scope, attempted);
CREATE INDEX IF NOT EXISTS invite_attempts_time ON invite_attempts(attempted);
CREATE TABLE IF NOT EXISTS invites (
    code TEXT PRIMARY KEY,
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    role TEXT NOT NULL CHECK(role IN ('editor', 'reader')),
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS components (
    id INTEGER PRIMARY KEY,
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    sku TEXT NOT NULL COLLATE NOCASE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('standard', 'custom')),
    catalog_code TEXT,
    manufacturer TEXT NOT NULL,
    model TEXT NOT NULL,
    footprint TEXT NOT NULL,
    specs TEXT NOT NULL,
    drawing TEXT NOT NULL,
    supplier TEXT NOT NULL,
    UNIQUE (warehouse, sku),
    UNIQUE (warehouse, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS component_catalog_code
ON components(warehouse, catalog_code) WHERE catalog_code IS NOT NULL;

CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY,
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    name TEXT NOT NULL COLLATE NOCASE,
    UNIQUE (warehouse, name),
    UNIQUE (warehouse, id)
);

CREATE TABLE IF NOT EXISTS stock_balances (
    warehouse INTEGER NOT NULL,
    component INTEGER NOT NULL,
    location INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 0 AND 2147483647),
    PRIMARY KEY (warehouse, component, location),
    FOREIGN KEY (warehouse, component) REFERENCES components(warehouse, id),
    FOREIGN KEY (warehouse, location) REFERENCES locations(warehouse, id)
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY,
    warehouse INTEGER NOT NULL,
    component INTEGER NOT NULL,
    location INTEGER NOT NULL,
    actor INTEGER NOT NULL REFERENCES accounts(id),
    operation_key TEXT NOT NULL,
    delta INTEGER NOT NULL CHECK (delta <> 0),
    balance INTEGER NOT NULL CHECK (balance BETWEEN 0 AND 2147483647),
    reason TEXT NOT NULL,
    reference TEXT NOT NULL,
    occurred_at INTEGER NOT NULL,
    UNIQUE (warehouse, actor, operation_key),
    FOREIGN KEY (warehouse, component, location) REFERENCES stock_balances(warehouse, component, location)
);
CREATE INDEX IF NOT EXISTS movements_by_warehouse ON stock_movements(warehouse, id DESC);

CREATE TABLE IF NOT EXISTS stock_operations (
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    actor INTEGER NOT NULL REFERENCES accounts(id),
    operation_key TEXT NOT NULL,
    request TEXT NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY (warehouse, actor, operation_key)
);

CREATE TABLE IF NOT EXISTS intake_drafts (
    id TEXT PRIMARY KEY,
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    actor INTEGER NOT NULL REFERENCES accounts(id),
    updated INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'closed', 'cancelled')),
    rows TEXT NOT NULL,
    completed TEXT NOT NULL DEFAULT '{}',
    UNIQUE (warehouse, id)
);
CREATE INDEX IF NOT EXISTS intake_drafts_by_warehouse ON intake_drafts(warehouse, updated DESC);

CREATE TABLE IF NOT EXISTS intake_receipts (
    id INTEGER PRIMARY KEY,
    warehouse INTEGER NOT NULL,
    draft TEXT NOT NULL,
    actor INTEGER NOT NULL REFERENCES accounts(id),
    operation_key TEXT NOT NULL,
    request TEXT NOT NULL,
    result TEXT NOT NULL,
    UNIQUE (draft, operation_key),
    FOREIGN KEY (warehouse, draft) REFERENCES intake_drafts(warehouse, id)
);

CREATE TABLE IF NOT EXISTS intake_market_claims (
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    entry TEXT NOT NULL,
    receipt INTEGER NOT NULL REFERENCES intake_receipts(id),
    PRIMARY KEY (warehouse, entry)
);

CREATE TABLE IF NOT EXISTS bom_sources (
    id TEXT PRIMARY KEY,
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    name TEXT NOT NULL,
    content BLOB NOT NULL,
    UNIQUE (warehouse, id)
);

CREATE TABLE IF NOT EXISTS bom_batches (
    id TEXT PRIMARY KEY,
    warehouse INTEGER NOT NULL,
    source TEXT NOT NULL,
    actor INTEGER NOT NULL REFERENCES accounts(id),
    updated INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    settings TEXT NOT NULL,
    confirmed_request TEXT,
    receipt TEXT,
    reversal TEXT,
    UNIQUE (warehouse, id),
    FOREIGN KEY (warehouse, source) REFERENCES bom_sources(warehouse, id)
);
CREATE INDEX IF NOT EXISTS bom_batches_by_warehouse ON bom_batches(warehouse, updated DESC);

CREATE TABLE IF NOT EXISTS bom_component_refs (
    warehouse INTEGER NOT NULL,
    batch TEXT NOT NULL,
    component INTEGER NOT NULL,
    PRIMARY KEY (warehouse, batch, component),
    FOREIGN KEY (warehouse, batch) REFERENCES bom_batches(warehouse, id),
    FOREIGN KEY (warehouse, component) REFERENCES components(warehouse, id)
);

CREATE TABLE IF NOT EXISTS bom_mapping_templates (
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    name TEXT NOT NULL COLLATE NOCASE,
    mapping TEXT NOT NULL,
    PRIMARY KEY (warehouse, name)
);

CREATE TABLE IF NOT EXISTS bom_catalog_cache (
    warehouse INTEGER NOT NULL REFERENCES warehouses(id),
    code TEXT NOT NULL,
    details TEXT NOT NULL,
    updated INTEGER NOT NULL,
    PRIMARY KEY (warehouse, code)
);
