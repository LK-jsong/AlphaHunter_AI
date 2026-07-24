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


settings = Settings()
