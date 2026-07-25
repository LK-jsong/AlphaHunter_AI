import subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def run(*args):
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)
def main():
    run("scripts/sync_moomoo_universe.py")
    run("scripts/update_scan_targets.py")
    run("scripts/run_daily_scan.py")
if __name__ == "__main__":
    main()
