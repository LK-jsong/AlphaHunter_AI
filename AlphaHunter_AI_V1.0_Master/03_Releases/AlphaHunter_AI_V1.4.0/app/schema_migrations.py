from __future__ import annotations

import sqlite3


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_column(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    definition: str,
) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def apply_schema_migrations(conn: sqlite3.Connection) -> None:
    """Bring older local SQLite databases up to the current MVP design schema."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='stock_master'"
    ).fetchone():
        return

    conn.executescript(
        """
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
        """
    )

    _add_column(
        conn, "etf_instrument", "leverage_multiplier",
        "REAL NOT NULL DEFAULT 1",
    )
    _add_column(
        conn, "etf_instrument", "leverage_type",
        "TEXT NOT NULL DEFAULT 'STANDARD'",
    )

    _add_column(conn, "stock_master", "currency", "TEXT NOT NULL DEFAULT 'USD'")
    _add_column(conn, "stock_master", "ipo_date", "TEXT")
    _add_column(conn, "stock_master", "delisted_date", "TEXT")
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='signal_outcome'"
    ).fetchone():
        _add_column(
            conn, "signal_outcome", "evaluation_status",
            "TEXT NOT NULL DEFAULT 'PENDING'",
        )
        _add_column(
            conn, "signal_outcome", "model_version",
            "TEXT NOT NULL DEFAULT 'signal-validation-v1'",
        )
        _add_column(
            conn, "signal_outcome", "updated_at",
            "TEXT",
        )
        conn.executescript(
            """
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
            """
        )
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_intelligence'"
    ).fetchone():
        _add_column(
            conn, "event_intelligence", "classification_method",
            "TEXT NOT NULL DEFAULT 'RULE'",
        )
        _add_column(
            conn, "event_intelligence", "review_status",
            "TEXT NOT NULL DEFAULT 'NOT_REQUIRED'",
        )
        _add_column(conn, "event_intelligence", "ai_request_id", "INTEGER")
        conn.executescript(
            """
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
            """
        )
        _add_column(conn, "ai_usage_log", "response_json", "TEXT")
    _add_column(
        conn,
        "stock_daily",
        "is_final",
        "INTEGER NOT NULL DEFAULT 1 CHECK (is_final IN (0,1))",
    )
    conn.executescript(
        """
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
        CREATE INDEX IF NOT EXISTS idx_pipeline_run_date
        ON pipeline_run(run_date, pipeline_run_id DESC);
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
        """
    )
    _add_column(conn, "job_run", "pipeline_run_id", "INTEGER")
    _add_column(conn, "job_run", "stage_name", "TEXT")
    _add_column(conn, "job_run", "stage_order", "INTEGER")
    _add_column(conn, "job_run", "attempt_no", "INTEGER NOT NULL DEFAULT 1")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_job_run_pipeline_stage
        ON job_run(pipeline_run_id, stage_order, attempt_no)
        """
    )
    conn.executescript(
        """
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
            extreme_move_risk_level TEXT,
            upside_score REAL,
            direction_label TEXT,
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
        CREATE TABLE IF NOT EXISTS extreme_move_alert (
            stock_id INTEGER NOT NULL,
            alert_date TEXT NOT NULL,
            as_of_time TEXT NOT NULL,
            predicted_for_date TEXT NOT NULL,
            risk_score REAL NOT NULL CHECK (risk_score BETWEEN 0 AND 100),
            risk_level TEXT NOT NULL CHECK (
                risk_level IN ('NORMAL','ELEVATED','HIGH')
            ),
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
        """
    )
    conn.execute(
        """
        UPDATE stock_daily
        SET is_final=0
        WHERE data_source='moomoo-opend-screener'
        """
    )
    _add_column(conn, "scan_target", "scan_datetime", "TEXT")
    _add_column(conn, "scan_target_change", "scan_datetime", "TEXT")
    _add_column(conn, "scan_run", "scan_datetime", "TEXT")
    _add_column(conn, "scan_run_result", "scan_datetime", "TEXT")
    _add_column(
        conn, "scan_run_result", "industry", "TEXT NOT NULL DEFAULT '未分類'"
    )
    _add_column(conn, "scan_run_result", "previous_close", "REAL")
    _add_column(conn, "scan_run_result", "price_change", "REAL")
    _add_column(conn, "scan_run_result", "price_change_pct", "REAL")
    _add_column(conn, "scan_run_result", "extreme_move_risk_score", "REAL")
    _add_column(conn, "scan_run_result", "extreme_move_risk_level", "TEXT")
    _add_column(conn, "scan_run_result", "upside_score", "REAL")
    _add_column(conn, "scan_run_result", "direction_label", "TEXT")
    _add_column(conn, "scan_run_result", "predicted_for_date", "TEXT")
    _add_column(
        conn,
        "scan_run_result",
        "extreme_move_factors_json",
        "TEXT NOT NULL DEFAULT '[]'",
    )
    conn.execute(
        """
        UPDATE scan_run_result
        SET extreme_move_risk_score=(
                SELECT ema.risk_score FROM extreme_move_alert ema
                JOIN scan_run sr ON sr.scan_date=ema.alert_date
                WHERE sr.run_id=scan_run_result.run_id
                  AND ema.stock_id=scan_run_result.stock_id
            ),
            extreme_move_risk_level=COALESCE((
                SELECT ema.risk_level FROM extreme_move_alert ema
                JOIN scan_run sr ON sr.scan_date=ema.alert_date
                WHERE sr.run_id=scan_run_result.run_id
                  AND ema.stock_id=scan_run_result.stock_id
            ), extreme_move_risk_level),
            upside_score=(
                SELECT ema.upside_score FROM extreme_move_alert ema
                JOIN scan_run sr ON sr.scan_date=ema.alert_date
                WHERE sr.run_id=scan_run_result.run_id
                  AND ema.stock_id=scan_run_result.stock_id
            ),
            direction_label=(
                SELECT ema.direction_label FROM extreme_move_alert ema
                JOIN scan_run sr ON sr.scan_date=ema.alert_date
                WHERE sr.run_id=scan_run_result.run_id
                  AND ema.stock_id=scan_run_result.stock_id
            ),
            predicted_for_date=(
                SELECT ema.predicted_for_date FROM extreme_move_alert ema
                JOIN scan_run sr ON sr.scan_date=ema.alert_date
                WHERE sr.run_id=scan_run_result.run_id
                  AND ema.stock_id=scan_run_result.stock_id
            ),
            extreme_move_factors_json=COALESCE((
                SELECT ema.factors_json FROM extreme_move_alert ema
                JOIN scan_run sr ON sr.scan_date=ema.alert_date
                WHERE sr.run_id=scan_run_result.run_id
                  AND ema.stock_id=scan_run_result.stock_id
            ), extreme_move_factors_json, '[]')
        """
    )
    conn.execute(
        """
        UPDATE scan_target
        SET scan_datetime=COALESCE(scan_datetime, updated_at, added_date || 'T00:00:00')
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_target_change
        SET scan_datetime=COALESCE(
            scan_datetime, created_at, change_date || 'T00:00:00'
        )
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_run
        SET scan_datetime=COALESCE(scan_datetime, completed_at, started_at)
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_run_result
        SET scan_datetime=(
            SELECT sr.scan_datetime FROM scan_run sr
            WHERE sr.run_id=scan_run_result.run_id
        )
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_run_result
        SET industry=COALESCE(
            (
                SELECT COALESCE(NULLIF(sm.industry, ''), NULLIF(sm.sector, ''))
                FROM stock_master sm
                WHERE sm.stock_id=scan_run_result.stock_id
            ),
            '未分類'
        )
        WHERE industry IS NULL OR TRIM(industry)='' OR industry='未分類'
        """
    )
    conn.execute(
        """
        UPDATE scan_run_result
        SET previous_close=(
            SELECT sd.close
            FROM stock_daily sd
            WHERE sd.stock_id=scan_run_result.stock_id
              AND sd.trade_date < scan_run_result.market_date
              AND sd.close IS NOT NULL
            ORDER BY sd.trade_date DESC
            LIMIT 1
        )
        WHERE previous_close IS NULL AND market_date IS NOT NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_run_result
        SET price_change=price-previous_close,
            price_change_pct=CASE
                WHEN previous_close <> 0
                THEN (price-previous_close)/previous_close*100
                ELSE NULL
            END
        WHERE previous_close IS NOT NULL
          AND (price_change IS NULL OR price_change_pct IS NULL)
        """
    )
    conn.execute(
        """
        DELETE FROM scan_run_result
        WHERE run_id IN (
            SELECT run_id FROM scan_run
            WHERE run_id NOT IN (
                SELECT MAX(run_id) FROM scan_run GROUP BY scan_date
            )
        )
        """
    )
    conn.execute(
        """
        DELETE FROM scan_run
        WHERE run_id NOT IN (
            SELECT MAX(run_id) FROM scan_run GROUP BY scan_date
        )
        """
    )
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_scan_run_datetime
        ON scan_run(scan_datetime DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_scan_run_date_unique
        ON scan_run(scan_date);
        CREATE INDEX IF NOT EXISTS idx_scan_run_result_datetime
        ON scan_run_result(scan_datetime DESC, rank_no);
        """
    )
