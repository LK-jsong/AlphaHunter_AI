from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import date
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.pipeline import default_stages, run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the resumable AlphaHunter daily pipeline.")
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--from-stage", help="Skip preceding stages (for maintenance/verification).")
    parser.add_argument("--history-limit", type=int, default=settings.market_history_limit)
    parser.add_argument("--skip-backup", action="store_true")
    args = parser.parse_args()

    stages = list(default_stages(args.as_of, args.history_limit, settings, args.skip_backup))
    if args.from_stage:
        names = [stage.name for stage in stages]
        requested = args.from_stage.upper()
        if requested not in names:
            parser.error(f"--from-stage must be one of: {', '.join(names)}")
        boundary = names.index(requested)
        stages = [
            replace(stage, enabled=False, skip_reason="--from-stageより前の工程")
            if index < boundary else stage
            for index, stage in enumerate(stages)
        ]

    result = run_pipeline(
        settings.db_path,
        args.as_of,
        stages,
        resume=args.resume,
    )
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    if result.status in ("FAILED", "PARTIAL"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
