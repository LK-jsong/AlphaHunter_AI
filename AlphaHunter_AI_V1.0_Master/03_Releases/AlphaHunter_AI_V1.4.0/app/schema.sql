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
    currency TEXT NOT NULL DEFAULT 'USD',
    ipo_date TEXT,
    delisted_date TEXT,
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
    is_final INTEGER NOT NULL DEFAULT 1 CHECK (is_final IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_id, trade_date),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS market_snapshot (
    stock_id INTEGER NOT NULL,
    snapshot_time TEXT NOT NULL,
    quote_date TEXT NOT NULL,
    price REAL NOT NULL,
    previous_close REAL,
    open REAL,
    high REAL,
    low REAL,
    volume REAL,
    dollar_volume REAL,
    volume_ratio REAL,
    data_source TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_id, snapshot_time),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_market_snapshot_latest
ON market_snapshot(stock_id, snapshot_time DESC);

CREATE TABLE IF NOT EXISTS etf_instrument (
    market TEXT NOT NULL CHECK (market IN ('US','JP')),
    ticker TEXT NOT NULL,
    provider_symbol TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    currency TEXT NOT NULL,
    price REAL,
    price_date TEXT,
    long_term_return REAL,
    annual_volatility REAL,
    max_drawdown REAL,
    history_years REAL,
    risk_score REAL,
    risk_label TEXT CHECK (risk_label IN ('低','中','高')),
    recommendation_score REAL,
    recommendation_reason TEXT,
    expense_ratio REAL,
    net_assets REAL,
    leverage_multiplier REAL NOT NULL DEFAULT 1,
    leverage_type TEXT NOT NULL DEFAULT 'STANDARD'
        CHECK (leverage_type IN ('STANDARD','LEVERAGED','INVERSE')),
    metadata_source TEXT,
    price_source TEXT,
    profile_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT,
    PRIMARY KEY (market, ticker)
);

CREATE TABLE IF NOT EXISTS etf_price_history (
    market TEXT NOT NULL,
    ticker TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL NOT NULL,
    adjusted_close REAL,
    volume REAL,
    data_source TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (market, ticker, trade_date),
    FOREIGN KEY (market, ticker) REFERENCES etf_instrument(market, ticker)
);

CREATE INDEX IF NOT EXISTS idx_etf_ranking
ON etf_instrument(market, recommendation_score DESC);

CREATE TABLE IF NOT EXISTS scan_target (
    stock_id INTEGER PRIMARY KEY,
    added_date TEXT NOT NULL,
    last_qualified_date TEXT NOT NULL,
    reference_trade_date TEXT NOT NULL,
    reference_price REAL NOT NULL,
    reference_dollar_volume REAL NOT NULL DEFAULT 0,
    scan_datetime TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_scan_target_qualified_date
ON scan_target(last_qualified_date);

CREATE TABLE IF NOT EXISTS scan_target_change (
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    change_date TEXT NOT NULL,
    change_type TEXT NOT NULL CHECK (change_type IN ('ADDED','REMOVED')),
    reason TEXT NOT NULL,
    scan_datetime TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, change_date, change_type),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_scan_target_change_date
ON scan_target_change(change_date, change_type);

CREATE TABLE IF NOT EXISTS scan_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_date TEXT NOT NULL,
    scan_datetime TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    min_price REAL NOT NULL,
    max_price REAL,
    min_dollar_volume REAL NOT NULL,
    min_market_cap REAL NOT NULL,
    max_market_age_days INTEGER NOT NULL,
    target_count INTEGER NOT NULL,
    added_count INTEGER NOT NULL,
    removed_count INTEGER NOT NULL,
    evaluated_count INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'COMPLETED'
);

CREATE INDEX IF NOT EXISTS idx_scan_run_completed
ON scan_run(completed_at DESC);

CREATE INDEX IF NOT EXISTS idx_scan_run_datetime
ON scan_run(scan_datetime DESC);

CREATE TABLE IF NOT EXISTS scan_job_state (
    job_id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL DEFAULT 'SCAN',
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scan_job_state_latest
ON scan_job_state(job_type, updated_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_scan_run_date_unique
ON scan_run(scan_date);

CREATE TABLE IF NOT EXISTS scan_run_result (
    run_id INTEGER NOT NULL,
    stock_id INTEGER NOT NULL,
    rank_no INTEGER NOT NULL,
    scan_datetime TEXT NOT NULL,
    ticker TEXT NOT NULL,
    company_name TEXT NOT NULL,
    exchange TEXT NOT NULL,
    industry TEXT NOT NULL DEFAULT '未分類',
    price REAL NOT NULL,
    previous_close REAL,
    price_change REAL,
    price_change_pct REAL,
    extreme_move_risk_score REAL,
    extreme_move_risk_level TEXT CHECK (
        extreme_move_risk_level IN ('NORMAL','ELEVATED','HIGH')
    ),
    upside_score REAL,
    direction_label TEXT CHECK (
        direction_label IN ('BULLISH','NEUTRAL','BEARISH')
    ),
    predicted_for_date TEXT,
    extreme_move_factors_json TEXT NOT NULL DEFAULT '[]',
    alpha_score REAL NOT NULL,
    risk_score REAL NOT NULL,
    net_score REAL NOT NULL,
    dollar_volume REAL NOT NULL,
    rating TEXT NOT NULL,
    target_status TEXT NOT NULL,
    added_date TEXT NOT NULL,
    last_qualified_date TEXT NOT NULL,
    score_date TEXT,
    market_date TEXT,
    explanation TEXT NOT NULL,
    is_listed INTEGER NOT NULL CHECK (is_listed IN (0,1)),
    warning_free INTEGER NOT NULL CHECK (warning_free IN (0,1)),
    data_current INTEGER NOT NULL CHECK (data_current IN (0,1)),
    PRIMARY KEY (run_id, stock_id),
    FOREIGN KEY (run_id) REFERENCES scan_run(run_id),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_scan_run_result_rank
ON scan_run_result(run_id, rank_no);

CREATE INDEX IF NOT EXISTS idx_scan_run_result_datetime
ON scan_run_result(scan_datetime DESC, rank_no);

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

CREATE TABLE IF NOT EXISTS extreme_move_alert (
    stock_id INTEGER NOT NULL,
    alert_date TEXT NOT NULL,
    as_of_time TEXT NOT NULL,
    predicted_for_date TEXT NOT NULL,
    risk_score REAL NOT NULL CHECK (risk_score BETWEEN 0 AND 100),
    risk_level TEXT NOT NULL CHECK (risk_level IN ('NORMAL','ELEVATED','HIGH')),
    upside_score REAL NOT NULL CHECK (upside_score BETWEEN 0 AND 100),
    direction_label TEXT NOT NULL CHECK (
        direction_label IN ('BULLISH','NEUTRAL','BEARISH')
    ),
    reference_price REAL,
    previous_close REAL,
    factors_json TEXT NOT NULL DEFAULT '[]',
    model_version TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_id, alert_date),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_extreme_move_alert_date_risk
ON extreme_move_alert(alert_date, risk_score DESC);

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
    evaluation_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (evaluation_status IN ('PENDING','PARTIAL','COMPLETED')),
    model_version TEXT NOT NULL DEFAULT 'signal-validation-v1',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (signal_id) REFERENCES trade_signal(signal_id)
);

CREATE TABLE IF NOT EXISTS signal_outcome_horizon (
    signal_id INTEGER NOT NULL,
    horizon_days INTEGER NOT NULL CHECK (horizon_days IN (5,10,20)),
    entry_date TEXT NOT NULL,
    entry_price REAL NOT NULL CHECK (entry_price > 0),
    exit_date TEXT NOT NULL,
    exit_price REAL NOT NULL CHECK (exit_price > 0),
    gross_return REAL NOT NULL,
    net_return REAL NOT NULL,
    max_gain REAL NOT NULL,
    max_drawdown REAL NOT NULL,
    hit_20pct INTEGER NOT NULL CHECK (hit_20pct IN (0,1)),
    hit_50pct INTEGER NOT NULL CHECK (hit_50pct IN (0,1)),
    hit_100pct INTEGER NOT NULL CHECK (hit_100pct IN (0,1)),
    evaluated_at TEXT NOT NULL,
    model_version TEXT NOT NULL,
    PRIMARY KEY (signal_id, horizon_days),
    FOREIGN KEY (signal_id) REFERENCES trade_signal(signal_id)
);

CREATE TABLE IF NOT EXISTS signal_validation_summary (
    summary_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of_date TEXT NOT NULL,
    segment_type TEXT NOT NULL CHECK (segment_type IN ('ALL','SIGNAL_TYPE')),
    segment_value TEXT NOT NULL,
    horizon_days INTEGER NOT NULL CHECK (horizon_days IN (5,10,20)),
    eligible_count INTEGER NOT NULL,
    evaluated_count INTEGER NOT NULL,
    positive_count INTEGER NOT NULL,
    avg_return REAL,
    median_return REAL,
    positive_rate REAL,
    avg_max_gain REAL,
    avg_max_drawdown REAL,
    hit_20pct_rate REAL,
    hit_50pct_rate REAL,
    hit_100pct_rate REAL,
    model_version TEXT NOT NULL,
    generated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(as_of_date,segment_type,segment_value,horizon_days,model_version)
);

CREATE INDEX IF NOT EXISTS idx_signal_outcome_horizon_exit
ON signal_outcome_horizon(horizon_days, exit_date);

CREATE INDEX IF NOT EXISTS idx_signal_validation_summary_date
ON signal_validation_summary(as_of_date, segment_type, horizon_days);

CREATE INDEX IF NOT EXISTS idx_stock_daily_date
ON stock_daily(trade_date);

CREATE INDEX IF NOT EXISTS idx_event_stock_available
ON corporate_event(stock_id, available_time);

CREATE INDEX IF NOT EXISTS idx_score_date_net
ON score_daily(score_date, net_score DESC);

CREATE INDEX IF NOT EXISTS idx_signal_time
ON trade_signal(signal_time);


CREATE TABLE IF NOT EXISTS data_source (
    source_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL UNIQUE,
    source_kind TEXT NOT NULL,
    base_url TEXT,
    vendor TEXT,
    cost_tier TEXT NOT NULL DEFAULT 'FREE',
    rate_limit_note TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS news_item (
    news_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    published_at TEXT NOT NULL,
    headline TEXT NOT NULL,
    summary TEXT,
    source_name TEXT,
    source_url TEXT,
    dedupe_hash TEXT NOT NULL UNIQUE,
    sentiment REAL CHECK (sentiment IS NULL OR sentiment BETWEEN -1 AND 1),
    relevance_score REAL CHECK (relevance_score IS NULL OR relevance_score BETWEEN 0 AND 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS stock_feature_daily (
    feature_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    trade_date TEXT NOT NULL,
    return_1d REAL,
    return_5d REAL,
    return_20d REAL,
    volume_ratio_20d REAL,
    volume_trend_5d REAL,
    breakout_20d INTEGER NOT NULL DEFAULT 0 CHECK (breakout_20d IN (0,1)),
    news_count_7d INTEGER NOT NULL DEFAULT 0,
    positive_event_count_30d INTEGER NOT NULL DEFAULT 0,
    insider_buy_value_90d REAL NOT NULL DEFAULT 0,
    offering_risk_180d INTEGER NOT NULL DEFAULT 0 CHECK (offering_risk_180d IN (0,1)),
    reverse_split_365d INTEGER NOT NULL DEFAULT 0 CHECK (reverse_split_365d IN (0,1)),
    cash_runway_months REAL,
    short_interest_pct REAL,
    social_heat_ratio REAL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, trade_date),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS score_component (
    component_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    score_date TEXT NOT NULL,
    model_version TEXT NOT NULL,
    component_name TEXT NOT NULL,
    raw_value REAL,
    normalized_value REAL,
    weight REAL NOT NULL,
    points REAL NOT NULL,
    explanation TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, score_date, model_version, component_name),
    FOREIGN KEY (stock_id, score_date) REFERENCES score_daily(stock_id, score_date)
);

CREATE TABLE IF NOT EXISTS signal_history (
    signal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    signal_time TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    from_rating TEXT,
    to_rating TEXT,
    score_date TEXT,
    model_version TEXT,
    entry_reference_price REAL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, trade_date, signal_type, model_version),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id),
    FOREIGN KEY (stock_id, score_date) REFERENCES score_daily(stock_id, score_date)
);

CREATE TABLE IF NOT EXISTS case_master (
    case_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    case_name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    trigger_date TEXT NOT NULL,
    end_date TEXT,
    max_gain_pct REAL,
    case_type TEXT NOT NULL,
    predictability TEXT,
    summary TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, case_name),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE TABLE IF NOT EXISTS case_event (
    case_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    event_id INTEGER,
    event_date TEXT NOT NULL,
    days_before_trigger INTEGER,
    signal_strength INTEGER NOT NULL DEFAULT 1 CHECK (signal_strength BETWEEN 1 AND 5),
    was_publicly_actionable INTEGER NOT NULL DEFAULT 0 CHECK (was_publicly_actionable IN (0,1)),
    analyst_note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (case_id) REFERENCES case_master(case_id),
    FOREIGN KEY (event_id) REFERENCES corporate_event(event_id)
);

CREATE TABLE IF NOT EXISTS job_run (
    job_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline_run_id INTEGER,
    stage_name TEXT,
    stage_order INTEGER,
    attempt_no INTEGER NOT NULL DEFAULT 1,
    job_name TEXT NOT NULL,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    rows_read INTEGER NOT NULL DEFAULT 0,
    rows_written INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (pipeline_run_id) REFERENCES pipeline_run(pipeline_run_id)
);

CREATE TABLE IF NOT EXISTS pipeline_run (
    pipeline_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date TEXT NOT NULL,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'RUNNING'
        CHECK (status IN ('RUNNING','SUCCESS','FAILED','PARTIAL')),
    current_stage TEXT,
    message TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS data_quality_issue (
    issue_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_run_id INTEGER,
    stock_id INTEGER,
    table_name TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'WARN',
    issue_date TEXT,
    source_record TEXT,
    message TEXT,
    resolved INTEGER NOT NULL DEFAULT 0 CHECK (resolved IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (job_run_id) REFERENCES job_run(job_run_id),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
);

CREATE INDEX IF NOT EXISTS idx_news_stock_published
ON news_item(stock_id, published_at);

CREATE INDEX IF NOT EXISTS idx_stock_feature_daily
ON stock_feature_daily(stock_id, trade_date);

CREATE INDEX IF NOT EXISTS idx_score_component_lookup
ON score_component(stock_id, score_date, model_version);

CREATE INDEX IF NOT EXISTS idx_signal_history_time
ON signal_history(signal_time, signal_type);

CREATE INDEX IF NOT EXISTS idx_case_event_timing
ON case_event(case_id, days_before_trigger);

CREATE INDEX IF NOT EXISTS idx_job_run_status
ON job_run(job_name, status, started_at);

CREATE INDEX IF NOT EXISTS idx_pipeline_run_date
ON pipeline_run(run_date, pipeline_run_id DESC);

CREATE INDEX IF NOT EXISTS idx_job_run_pipeline_stage
ON job_run(pipeline_run_id, stage_order, attempt_no);

CREATE INDEX IF NOT EXISTS idx_data_quality_open
ON data_quality_issue(resolved, severity, table_name);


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
    classification_method TEXT NOT NULL DEFAULT 'RULE',
    review_status TEXT NOT NULL DEFAULT 'NOT_REQUIRED',
    ai_request_id INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(stock_id, document_id, event_code),
    FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id),
    FOREIGN KEY (document_id) REFERENCES event_raw_document(document_id)
);

CREATE TABLE IF NOT EXISTS ai_usage_log (
    ai_request_id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation TEXT NOT NULL,
    model TEXT NOT NULL,
    document_id INTEGER,
    request_key TEXT,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0,
    fallback_reason TEXT,
    error_message TEXT,
    response_json TEXT,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    FOREIGN KEY (document_id) REFERENCES event_raw_document(document_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_usage_month
ON ai_usage_log(started_at, status, operation);

CREATE INDEX IF NOT EXISTS idx_ai_usage_request
ON ai_usage_log(request_key, model, status);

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
