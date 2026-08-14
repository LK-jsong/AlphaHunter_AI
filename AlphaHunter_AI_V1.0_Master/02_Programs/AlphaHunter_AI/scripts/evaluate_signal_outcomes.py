from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.signal_validation import evaluate_signal_outcomes


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(
        description="Finalize matured 5/10/20 trading-day signal outcomes."
    )
    value.add_argument("--as-of", default=date.today().isoformat())
    value.add_argument("--slippage-bps", type=float, default=25.0)
    value.add_argument("--commission-bps", type=float, default=0.0)
    return value


def main() -> None:
    args = parser().parse_args()
    with get_connection() as conn:
        result = evaluate_signal_outcomes(
            conn, args.as_of,
            slippage_bps=args.slippage_bps,
            commission_bps=args.commission_bps,
        )
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
