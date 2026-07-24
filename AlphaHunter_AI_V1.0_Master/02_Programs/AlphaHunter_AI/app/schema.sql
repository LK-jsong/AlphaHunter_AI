PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stock_master (
    stock_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL UNIQUE,
    company_name TEXT,
    exchange TEXT,
    security_type TEXT NOT NULL DEFAULT 'COMMON',
    sector TEXT,
    industry TEXT,
    cik TEXT,
    market_cap_usd REAL,
    float_shares REAL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock_daily (
    stock_id INTEGER NOT NULL,
    trade_date TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    adjusted_close REAL,
    volume REAL,
    dollar_volume REAL,
    volume_ratio_20d REAL,
    return_1d REAL,
    return_5d REAL,
    return_20d REAL,
    breakout_20d INTEGER DEFAULT 0,
    data_source TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_id, trade_date),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS corporate_event (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    event_time TEXT NOT NULL,
    available_time TEXT NOT NULL,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    source_name TEXT,
    source_url TEXT,
    sentiment_score REAL,
    materiality_score REAL,
    is_verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, event_time, event_type, title),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS insider_trade (
    insider_trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    filing_date TEXT,
    transaction_date TEXT,
    insider_name TEXT,
    insider_role TEXT,
    transaction_code TEXT,
    shares REAL,
    price REAL,
    transaction_value REAL,
    ownership_type TEXT,
    source_url TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS score_daily (
    stock_id INTEGER NOT NULL,
    score_date TEXT NOT NULL,
    news_score REAL NOT NULL DEFAULT 0,
    event_continuity_score REAL NOT NULL DEFAULT 0,
    volume_score REAL NOT NULL DEFAULT 0,
    float_score REAL NOT NULL DEFAULT 0,
    insider_score REAL NOT NULL DEFAULT 0,
    technical_score REAL NOT NULL DEFAULT 0,
    fundamental_score REAL NOT NULL DEFAULT 0,
    social_score REAL NOT NULL DEFAULT 0,
    option_score REAL NOT NULL DEFAULT 0,
    alpha_score REAL NOT NULL DEFAULT 0,
    risk_score REAL NOT NULL DEFAULT 0,
    net_score REAL NOT NULL DEFAULT 0,
    rating TEXT NOT NULL DEFAULT 'IGNORE',
    explanation TEXT,
    model_version TEXT NOT NULL DEFAULT 'rule-v1',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_id, score_date),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS trade_signal (
    signal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    signal_time TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    alpha_score REAL,
    risk_score REAL,
    suggested_position_pct REAL,
    trigger_reason TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS case_library (
    case_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    case_name TEXT NOT NULL,
    start_date TEXT,
    trigger_date TEXT,
    peak_date TEXT,
    max_return_pct REAL,
    case_type TEXT,
    predictable_level TEXT,
    key_signals TEXT,
    lessons TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS signal_outcome (
    outcome_id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id INTEGER NOT NULL UNIQUE,
    return_5d REAL,
    return_10d REAL,
    return_20d REAL,
    max_gain_20d REAL,
    max_drawdown_20d REAL,
    hit_20pct INTEGER,
    hit_50pct INTEGER,
    hit_100pct INTEGER,
    evaluated_at TEXT,
    FOREIGN KEY (signal_id) REFERENCES trade_signal(signal_id)
);

CREATE INDEX IF NOT EXISTS idx_stock_daily_date
ON stock_daily(trade_date);

CREATE INDEX IF NOT EXISTS idx_event_stock_available
ON corporate_event(stock_id, available_time);

CREATE INDEX IF NOT EXISTS idx_score_date_net
ON score_daily(score_date, net_score DESC);

CREATE INDEX IF NOT EXISTS idx_signal_time
ON trade_signal(signal_time);


CREATE TABLE IF NOT EXISTS event_raw_document (
    document_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    source_type TEXT NOT NULL,
    form_type TEXT,
    accession_no TEXT,
    published_at TEXT NOT NULL,
    available_time TEXT NOT NULL,
    source_url TEXT,
    title TEXT,
    raw_text TEXT NOT NULL,
    content_hash TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(source_type, accession_no),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS event_intelligence (
    intelligence_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    document_id INTEGER,
    event_code TEXT NOT NULL,
    category_code TEXT NOT NULL,
    polarity INTEGER NOT NULL,
    signed_score REAL NOT NULL,
    confidence REAL NOT NULL,
    materiality_score REAL NOT NULL,
    severity TEXT NOT NULL,
    repeat_count_30d INTEGER NOT NULL DEFAULT 0,
    event_time TEXT NOT NULL,
    available_time TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    evidence_json TEXT,
    explanation TEXT,
    model_version TEXT NOT NULL DEFAULT 'event-rule-v1',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, document_id, event_code),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id),
    FOREIGN KEY (document_id) REFERENCES event_raw_document(document_id)
);

CREATE TABLE IF NOT EXISTS event_case_feature (
    case_feature_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    event_code TEXT NOT NULL,
    event_count_30d INTEGER NOT NULL DEFAULT 0,
    max_signed_score REAL NOT NULL DEFAULT 0,
    avg_confidence REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(case_id, event_code),
    FOREIGN KEY (case_id) REFERENCES case_library(case_id)
);

CREATE INDEX IF NOT EXISTS idx_event_intel_stock_time
ON event_intelligence(stock_id, available_time);

CREATE INDEX IF NOT EXISTS idx_event_intel_code_score
ON event_intelligence(event_code, signed_score);


CREATE TABLE IF NOT EXISTS sec_filing (
    sec_filing_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    cik TEXT NOT NULL,
    accession_no TEXT NOT NULL UNIQUE,
    form_type TEXT NOT NULL,
    filing_date TEXT NOT NULL,
    report_date TEXT,
    acceptance_datetime TEXT,
    available_time TEXT NOT NULL,
    primary_document TEXT NOT NULL,
    primary_doc_description TEXT,
    sec_items TEXT,
    file_number TEXT,
    archive_url TEXT,
    status TEXT NOT NULL DEFAULT 'DISCOVERED',
    content_hash TEXT,
    downloaded_at TEXT,
    parsed_at TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS sec_8k_item (
    sec_8k_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sec_filing_id INTEGER NOT NULL,
    item_code TEXT NOT NULL,
    item_hint TEXT,
    section_text TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(sec_filing_id, item_code),
    FOREIGN KEY (sec_filing_id) REFERENCES sec_filing(sec_filing_id)
);

CREATE TABLE IF NOT EXISTS sec_form4_transaction (
    sec_transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sec_filing_id INTEGER NOT NULL,
    stock_id INTEGER NOT NULL,
    owner_name TEXT,
    owner_role TEXT,
    transaction_date TEXT,
    security_title TEXT,
    transaction_code TEXT,
    acquired_disposed TEXT,
    shares REAL,
    price REAL,
    transaction_value REAL,
    direct_or_indirect TEXT,
    is_derivative INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sec_filing_id) REFERENCES sec_filing(sec_filing_id),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS sec_sync_state (
    stock_id INTEGER PRIMARY KEY,
    last_accession_no TEXT,
    last_filing_date TEXT,
    last_synced_at TEXT,
    last_status TEXT,
    error_message TEXT,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_sec_filing_stock_date
ON sec_filing(stock_id, filing_date DESC);

CREATE INDEX IF NOT EXISTS idx_sec_filing_form_date
ON sec_filing(form_type, filing_date DESC);

CREATE INDEX IF NOT EXISTS idx_sec_form4_stock_date
ON sec_form4_transaction(stock_id, transaction_date DESC);


CREATE TABLE IF NOT EXISTS financial_fact (
    financial_fact_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    metric_code TEXT NOT NULL,
    taxonomy TEXT NOT NULL DEFAULT 'us-gaap',
    concept_code TEXT NOT NULL,
    unit TEXT NOT NULL,
    fact_value REAL NOT NULL,
    period_start TEXT,
    period_end TEXT NOT NULL,
    filed_date TEXT NOT NULL,
    available_time TEXT NOT NULL,
    form_type TEXT,
    fiscal_year INTEGER,
    fiscal_period TEXT,
    accession_no TEXT,
    frame TEXT,
    data_source TEXT NOT NULL DEFAULT 'SEC_COMPANYFACTS',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id,metric_code,concept_code,unit,period_start,period_end,filed_date,form_type),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS financial_analysis (
    stock_id INTEGER NOT NULL,
    analysis_date TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    revenue REAL,
    revenue_growth REAL,
    gross_profit REAL,
    gross_profit_growth REAL,
    gross_margin REAL,
    operating_income REAL,
    net_income REAL,
    operating_cash_flow REAL,
    operating_cash_flow_growth REAL,
    operating_cash_flow_margin REAL,
    capex REAL,
    free_cash_flow REAL,
    cash REAL,
    assets REAL,
    liabilities REAL,
    current_assets REAL,
    current_liabilities REAL,
    current_ratio REAL,
    liabilities_to_assets REAL,
    shares_outstanding REAL,
    shares_growth REAL,
    growth_score REAL NOT NULL,
    quality_score REAL NOT NULL,
    balance_score REAL NOT NULL,
    fundamental_score REAL NOT NULL,
    cash_risk REAL NOT NULL,
    dilution_risk REAL NOT NULL,
    financial_risk_score REAL NOT NULL,
    rating TEXT NOT NULL,
    explanation TEXT,
    model_version TEXT NOT NULL DEFAULT 'financial-rule-v1',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(stock_id,analysis_date,as_of_date),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS financial_sync_state (
    stock_id INTEGER PRIMARY KEY,
    last_synced_at TEXT,
    last_status TEXT,
    facts_imported INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_financial_fact_metric_period
ON financial_fact(stock_id,metric_code,period_end,filed_date);

CREATE INDEX IF NOT EXISTS idx_financial_analysis_score
ON financial_analysis(analysis_date,fundamental_score DESC);


CREATE TABLE IF NOT EXISTS case_snapshot (
    case_snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    stock_id INTEGER NOT NULL,
    case_name TEXT NOT NULL,
    anchor_date TEXT NOT NULL,
    window_start TEXT,
    case_type TEXT NOT NULL DEFAULT 'PRE_BREAKOUT',
    thesis TEXT,
    source_quality TEXT NOT NULL DEFAULT 'RESEARCHED',
    feature_json TEXT NOT NULL,
    normalized_feature_json TEXT NOT NULL,
    feature_coverage REAL NOT NULL,
    vector_version TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(case_id,anchor_date,vector_version),
    FOREIGN KEY (case_id) REFERENCES case_library(case_id),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS case_outcome (
    case_snapshot_id INTEGER PRIMARY KEY,
    anchor_close REAL,
    return_5d REAL,
    return_10d REAL,
    return_20d REAL,
    return_30d REAL,
    max_gain_30d REAL,
    max_drawdown_30d REAL,
    hit_50pct_30d INTEGER,
    hit_100pct_30d INTEGER,
    available_days INTEGER,
    calculated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (case_snapshot_id) REFERENCES case_snapshot(case_snapshot_id)
);

CREATE TABLE IF NOT EXISTS similarity_run (
    similarity_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    as_of_date TEXT NOT NULL,
    vector_version TEXT NOT NULL,
    feature_json TEXT NOT NULL,
    normalized_feature_json TEXT NOT NULL,
    feature_coverage REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id,as_of_date,vector_version),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS similarity_match (
    similarity_run_id INTEGER NOT NULL,
    rank_no INTEGER NOT NULL,
    case_snapshot_id INTEGER NOT NULL,
    total_similarity REAL NOT NULL,
    market_similarity REAL NOT NULL,
    event_similarity REAL NOT NULL,
    financial_similarity REAL NOT NULL,
    overlap_ratio REAL NOT NULL,
    explanation TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(similarity_run_id,rank_no),
    UNIQUE(similarity_run_id,case_snapshot_id),
    FOREIGN KEY (similarity_run_id) REFERENCES similarity_run(similarity_run_id),
    FOREIGN KEY (case_snapshot_id) REFERENCES case_snapshot(case_snapshot_id)
);

CREATE TABLE IF NOT EXISTS case_validation_summary (
    validation_date TEXT NOT NULL,
    similarity_bucket TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    avg_return_5d REAL,
    avg_return_20d REAL,
    avg_max_gain_30d REAL,
    hit_50pct_rate REAL,
    hit_100pct_rate REAL,
    avg_max_drawdown_30d REAL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(validation_date,similarity_bucket)
);

CREATE INDEX IF NOT EXISTS idx_case_snapshot_stock_anchor
ON case_snapshot(stock_id,anchor_date);

CREATE INDEX IF NOT EXISTS idx_similarity_match_score
ON similarity_match(total_similarity DESC);

CREATE INDEX IF NOT EXISTS idx_case_outcome_gain
ON case_outcome(max_gain_30d DESC);


CREATE TABLE IF NOT EXISTS backtest_run (
    backtest_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    config_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'CREATED',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS backtest_signal (
    backtest_signal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    backtest_run_id INTEGER NOT NULL,
    stock_id INTEGER NOT NULL,
    signal_date TEXT NOT NULL,
    alpha_score REAL NOT NULL,
    risk_score REAL NOT NULL,
    net_score REAL NOT NULL,
    similarity_score REAL NOT NULL,
    feature_coverage REAL NOT NULL,
    dollar_volume REAL NOT NULL,
    signal_strength REAL NOT NULL,
    rating TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(backtest_run_id,stock_id,signal_date),
    FOREIGN KEY (backtest_run_id) REFERENCES backtest_run(backtest_run_id),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS backtest_signal_outcome (
    backtest_signal_id INTEGER NOT NULL,
    horizon_days INTEGER NOT NULL,
    entry_date TEXT,
    entry_price REAL,
    exit_date TEXT,
    exit_price REAL,
    gross_return REAL,
    net_return REAL,
    max_gain REAL,
    max_drawdown REAL,
    hit_20pct INTEGER,
    hit_50pct INTEGER,
    hit_100pct INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(backtest_signal_id,horizon_days),
    FOREIGN KEY (backtest_signal_id) REFERENCES backtest_signal(backtest_signal_id)
);

CREATE TABLE IF NOT EXISTS backtest_trade (
    backtest_trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    backtest_run_id INTEGER NOT NULL,
    stock_id INTEGER NOT NULL,
    signal_date TEXT NOT NULL,
    entry_date TEXT NOT NULL,
    entry_price REAL NOT NULL,
    shares REAL NOT NULL,
    capital_allocated REAL NOT NULL,
    exit_date TEXT,
    exit_price REAL,
    exit_reason TEXT,
    realized_return REAL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (backtest_run_id) REFERENCES backtest_run(backtest_run_id),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS backtest_equity_curve (
    backtest_run_id INTEGER NOT NULL,
    trade_date TEXT NOT NULL,
    equity REAL NOT NULL,
    cash REAL NOT NULL,
    market_value REAL NOT NULL,
    open_positions INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(backtest_run_id,trade_date),
    FOREIGN KEY (backtest_run_id) REFERENCES backtest_run(backtest_run_id)
);

CREATE TABLE IF NOT EXISTS backtest_summary (
    backtest_run_id INTEGER PRIMARY KEY,
    signal_count INTEGER NOT NULL,
    avg_return_5d REAL,
    avg_return_20d REAL,
    avg_return_30d REAL,
    avg_max_gain_30d REAL,
    avg_max_drawdown_30d REAL,
    hit_20pct_rate REAL,
    hit_50pct_rate REAL,
    hit_100pct_rate REAL,
    initial_capital REAL,
    final_equity REAL,
    portfolio_return REAL,
    portfolio_max_drawdown REAL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (backtest_run_id) REFERENCES backtest_run(backtest_run_id)
);

CREATE INDEX IF NOT EXISTS idx_backtest_signal_date_strength
ON backtest_signal(backtest_run_id,signal_date,signal_strength DESC);

CREATE INDEX IF NOT EXISTS idx_backtest_outcome_horizon
ON backtest_signal_outcome(horizon_days,net_return DESC);
