from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path(os.getenv("DB_PATH", "data/alphahunter.db"))
    db_backup_dir: Path = Path(os.getenv("DB_BACKUP_DIR", "data/backups"))
    sec_user_agent: str = os.getenv(
        "SEC_USER_AGENT",
        "AlphaHunterAI your-email@example.com",
    )
    max_ai_monthly_usd: float = float(os.getenv("MAX_AI_MONTHLY_USD", "20"))
    ai_classification_enabled: bool = os.getenv(
        "AI_CLASSIFICATION_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}
    ai_classification_model: str = os.getenv(
        "AI_CLASSIFICATION_MODEL", "gpt-5.6-luna"
    )
    ai_max_calls_per_run: int = int(os.getenv("AI_MAX_CALLS_PER_RUN", "50"))
    ai_max_document_chars: int = int(os.getenv("AI_MAX_DOCUMENT_CHARS", "12000"))
    ai_min_confidence: float = float(os.getenv("AI_MIN_CONFIDENCE", "0.65"))
    ai_input_usd_per_mtok: float = float(
        os.getenv("AI_INPUT_USD_PER_MTOK", "1.0")
    )
    ai_output_usd_per_mtok: float = float(
        os.getenv("AI_OUTPUT_USD_PER_MTOK", "6.0")
    )
    scan_limit: int = int(os.getenv("SCAN_LIMIT", "1000"))
    top_n: int = int(os.getenv("TOP_N", "20"))
    market_data_provider: str = os.getenv("MARKET_DATA_PROVIDER", "moomoo")
    moomoo_host: str = os.getenv("MOOMOO_OPEND_HOST", "127.0.0.1")
    moomoo_port: int = int(os.getenv("MOOMOO_OPEND_PORT", "11111"))
    moomoo_market: str = os.getenv("MOOMOO_MARKET", "US")
    moomoo_adjustment: str = os.getenv("MOOMOO_ADJUSTMENT", "qfq")
    moomoo_request_interval_seconds: float = float(
        os.getenv("MOOMOO_REQUEST_INTERVAL_SECONDS", "0.55")
    )
    market_history_limit: int = int(os.getenv("MARKET_HISTORY_LIMIT", "300"))
    market_history_period: str = os.getenv("MARKET_HISTORY_PERIOD", "6mo")
    market_daily_sync_period: str = os.getenv(
        "MARKET_DAILY_SYNC_PERIOD", "14d"
    )
    stored_market_fresh_days: int = int(
        os.getenv("STORED_MARKET_FRESH_DAYS", "1")
    )
    stored_market_max_age_days: int = int(
        os.getenv("STORED_MARKET_MAX_AGE_DAYS", "3")
    )
    yahoo_fallback_enabled: bool = os.getenv(
        "YAHOO_FALLBACK_ENABLED", "true"
    ).strip().lower() in {"1", "true", "yes", "on"}
    yahoo_fallback_target_limit: int = int(
        os.getenv("YAHOO_FALLBACK_TARGET_LIMIT", "100")
    )
    market_history_minimum_rows: int = int(
        os.getenv("MARKET_HISTORY_MINIMUM_ROWS", "120")
    )
    moomoo_news_candidate_limit: int = int(
        os.getenv("MOOMOO_NEWS_CANDIDATE_LIMIT", "50")
    )
    moomoo_news_max_items: int = int(
        os.getenv("MOOMOO_NEWS_MAX_ITEMS", "100")
    )
    moomoo_news_request_interval_seconds: float = float(
        os.getenv("MOOMOO_NEWS_REQUEST_INTERVAL_SECONDS", "3.1")
    )
    news_provider_order: tuple[str, ...] = tuple(
        item.strip().lower()
        for item in os.getenv("NEWS_PROVIDER_ORDER", "alpaca,fmp,opend").split(",")
        if item.strip()
    )
    alpaca_api_key: str = os.getenv("ALPACA_API_KEY", "")
    alpaca_api_secret: str = os.getenv("ALPACA_API_SECRET", "")
    fmp_api_key: str = os.getenv("FMP_API_KEY", "")
    fmp_earnings_future_days: int = int(
        os.getenv("FMP_EARNINGS_FUTURE_DAYS", "45")
    )
    sec_filings_per_stock: int = int(
        os.getenv("SEC_FILINGS_PER_STOCK", "25")
    )
    sec_sync_stock_limit: int = int(os.getenv("SEC_SYNC_STOCK_LIMIT", "50"))
    financial_sync_stock_limit: int = int(
        os.getenv("FINANCIAL_SYNC_STOCK_LIMIT", "50")
    )
    moomoo_opend_path: Path = Path(
        os.getenv(
            "MOOMOO_OPEND_PATH",
            r"D:\workspace_LK-Jsong\moomoo_OpenD_10.9.6918_Windows"
            r"\moomoo_OpenD_10.9.6918_Windows\OpenD.exe",
        )
    )
    moomoo_opend_start_timeout_seconds: float = float(
        os.getenv("MOOMOO_OPEND_START_TIMEOUT_SECONDS", "45")
    )
    eodhd_api_token: str = os.getenv("EODHD_API_TOKEN", "")
    eodhd_base_url: str = os.getenv("EODHD_BASE_URL", "https://eodhd.com/api")
    eodhd_timeout_seconds: float = float(
        os.getenv("EODHD_TIMEOUT_SECONDS", "30")
    )
    etf_history_period: str = os.getenv("ETF_HISTORY_PERIOD", "10y")
    scan_max_price: float | None = (
        float(os.environ["SCAN_MAX_PRICE"])
        if os.getenv("SCAN_MAX_PRICE", "").strip()
        else None
    )


settings = Settings()
