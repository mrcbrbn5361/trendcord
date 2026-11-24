-- Baseline schema (idempotent). Applied once per DB.
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    name TEXT,
    url TEXT,
    image_url TEXT,
    current_price REAL,
    original_price REAL,
    basket_price REAL,
    discount_pct REAL,
    campaign_name TEXT,
    campaign_type TEXT,
    campaign_end TEXT,
    last_checked TIMESTAMP,
    guild_id TEXT,
    user_id TEXT,
    channel_id TEXT,
    username TEXT DEFAULT '',
    avatar_url TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT,
    price REAL,
    basket_price REAL,
    timestamp DATETIME,
    FOREIGN KEY(product_id) REFERENCES products(product_id)
);

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    username TEXT DEFAULT '',
    avatar_url TEXT DEFAULT '',
    last_login TIMESTAMP
);

CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id TEXT PRIMARY KEY,
    auto_setup INTEGER DEFAULT 1,
    modules TEXT DEFAULT '{}',
    left_at TEXT
);

CREATE TABLE IF NOT EXISTS guild_setup_state (
    guild_id TEXT PRIMARY KEY,
    mode TEXT DEFAULT 'CLIENT',
    status TEXT DEFAULT 'PENDING',
    analyzed_roles TEXT,
    last_run_at TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS managed_entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    discord_id TEXT NOT NULL,
    key TEXT NOT NULL,
    spec TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    deleted_at TEXT,
    UNIQUE (guild_id, key)
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    product_id TEXT,
    guild_id TEXT,
    channel_id TEXT,
    target_price REAL,
    direction TEXT,
    triggered INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY,
    notify_dm INTEGER DEFAULT 1,
    notify_channel INTEGER DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_products_guild ON products(guild_id);
CREATE INDEX IF NOT EXISTS idx_products_user ON products(user_id);
CREATE INDEX IF NOT EXISTS idx_price_history_product ON price_history(product_id);
CREATE INDEX IF NOT EXISTS idx_alerts_user ON alerts(user_id);
CREATE INDEX IF NOT EXISTS idx_alerts_product ON alerts(product_id);