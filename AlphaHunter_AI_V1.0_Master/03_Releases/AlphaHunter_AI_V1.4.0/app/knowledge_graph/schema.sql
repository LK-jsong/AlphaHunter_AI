CREATE TABLE IF NOT EXISTS kg_build_run (
    kg_build_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of_time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    entity_count INTEGER NOT NULL DEFAULT 0,
    relation_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS kg_entity (
    kg_entity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    natural_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    source_table TEXT,
    source_id TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type,natural_key)
);

CREATE TABLE IF NOT EXISTS kg_relation (
    kg_relation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    relation_key TEXT NOT NULL UNIQUE,
    source_entity_id INTEGER NOT NULL,
    target_entity_id INTEGER NOT NULL,
    relation_type TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    valid_from TEXT,
    attributes_json TEXT NOT NULL DEFAULT '{}',
    source_table TEXT,
    source_id TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_entity_id) REFERENCES kg_entity(kg_entity_id),
    FOREIGN KEY (target_entity_id) REFERENCES kg_entity(kg_entity_id)
);

CREATE INDEX IF NOT EXISTS idx_kg_entity_type_name
ON kg_entity(entity_type,display_name);
CREATE INDEX IF NOT EXISTS idx_kg_relation_source_type
ON kg_relation(source_entity_id,relation_type);
CREATE INDEX IF NOT EXISTS idx_kg_relation_target_type
ON kg_relation(target_entity_id,relation_type);
