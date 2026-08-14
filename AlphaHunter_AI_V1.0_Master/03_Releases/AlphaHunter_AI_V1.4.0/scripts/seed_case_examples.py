from __future__ import annotations
import subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

CASES=[
    ("MRAI","2026-06-30","MRAI Continuous Improvement",
     "Continuous positive operating signals before repricing."),
    ("VEEE","2026-06-30","VEEE Event Shock",
     "Event-driven case with lower advance detectability."),
]

def main():
    for ticker,anchor,name,thesis in CASES:
        subprocess.run(
            [
                sys.executable,"scripts/create_case_snapshot.py",
                "--ticker",ticker,"--anchor-date",anchor,
                "--case-name",name,"--thesis",thesis
            ],
            cwd=ROOT,check=False
        )

if __name__=="__main__":
    main()
