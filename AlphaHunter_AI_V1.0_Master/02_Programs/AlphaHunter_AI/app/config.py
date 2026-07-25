from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path(os.getenv("DB_PATH", "data/alphahunter.db"))
    sec_user_agent: str = os.getenv(
        "SEC_USER_AGENT",
        "AlphaHunterAI your-email@example.com",
    )
    max_ai_monthly_usd: float = float(os.getenv("MAX_AI_MONTHLY_USD", "20"))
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
    scan_max_price: float | None = (
        float(os.environ["SCAN_MAX_PRICE"])
        if os.getenv("SCAN_MAX_PRICE", "").strip()
        else None
    )


settings = Settings()
