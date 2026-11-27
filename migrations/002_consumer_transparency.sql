-- Tuketici seffafligi ve karar destek katmani (idempotent)
CREATE TABLE IF NOT EXISTS price_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    seller_key TEXT,
    seller_name TEXT,
    price REAL,
    basket_price REAL,
    shipping_cost REAL DEFAULT 0,
    coupon_code TEXT,
    coupon_discount REAL DEFAULT 0,
    net_total REAL,
    sponsored INTEGER DEFAULT 0,
    stock_qty INTEGER,
    campaign_name TEXT,
    source TEXT,
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_obs_product ON price_observations(product_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_obs_seller ON price_observations(seller_key);

CREATE TABLE IF NOT EXISTS seller_signals (
    seller_key TEXT PRIMARY KEY,
    seller_name TEXT,
    cancel_rate REAL DEFAULT 0,
    stock_swing REAL DEFAULT 0,
    complaint_score REAL DEFAULT 0,
    late_ship_rate REAL DEFAULT 0,
    risk_score INTEGER DEFAULT 0,
    sample_size INTEGER DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS discount_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    window_days INTEGER NOT NULL,
    authenticity_score INTEGER NOT NULL,
    base_price REAL,
    campaign_price REAL,
    markup_pct REAL,
    inflated INTEGER DEFAULT 0,
    signal TEXT,
    confidence REAL,
    detail TEXT,
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dscore_product ON discount_scores(product_id, computed_at);

CREATE TABLE IF NOT EXISTS glitch_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    old_price REAL, new_price REAL, drop_pct REAL,
    median_7d REAL, detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    votes_for INTEGER DEFAULT 0, votes_against INTEGER DEFAULT 0,
    status TEXT DEFAULT 'PENDING', resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS glitch_votes (
    event_id INTEGER NOT NULL, user_id TEXT NOT NULL, vote INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (event_id, user_id)
);

CREATE TABLE IF NOT EXISTS review_anomalies (
    product_id TEXT PRIMARY KEY,
    listed_rating REAL, real_rating REAL,
    duplicate_count INTEGER DEFAULT 0,
    polarization REAL DEFAULT 0,
    anomaly_score INTEGER DEFAULT 0,
    computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS unit_price_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    pack_size REAL, unit TEXT,
    unit_price REAL,
    prev_pack_size REAL, prev_unit_price REAL,
    shrink_pct REAL,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock_pulses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    available_qty INTEGER,
    fit_signal TEXT, condition_signal TEXT,
    source TEXT, detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cross_platform_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    match_key TEXT,
    marketplace TEXT, url TEXT,
    net_price REAL, seller_name TEXT,
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_match_key ON cross_platform_matches(match_key);

CREATE TABLE IF NOT EXISTS coupon_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    marketplace TEXT, rule_json TEXT, min_cart REAL,
    discount REAL, expires_at TEXT, captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cart_preferences (
    user_id TEXT PRIMARY KEY,
    free_shipping_target REAL DEFAULT 0,
    preferred_product_ids TEXT DEFAULT '[]',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);