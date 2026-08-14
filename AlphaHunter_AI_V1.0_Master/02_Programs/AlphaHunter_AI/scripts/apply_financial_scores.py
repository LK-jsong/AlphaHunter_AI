"""Backward-compatible entry point for the Step 4 unified score calculator."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.recalculate_scores import main


if __name__ == "__main__":
    main()
