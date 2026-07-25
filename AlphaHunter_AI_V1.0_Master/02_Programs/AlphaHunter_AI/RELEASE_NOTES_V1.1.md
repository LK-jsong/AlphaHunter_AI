# AlphaHunter AI V1.1.0

Release date: 2026-07-25

## Included

- Persistent threshold-based scan target list
- Removal of inactive, delisted, delisting-warning, and stale-data stocks
- Japanese Web dashboard with editable thresholds and rescan action
- Immutable scan history snapshots with previous/next navigation
- Shared UTC `scan_datetime` across scan target, change, run, and result records
- moomoo OpenD daily-candle market data provider
- SQLite schema initialization and migrations

## Initial setup

```powershell
python -m pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_demo.py
```

Open and log in to moomoo OpenD, and confirm that `127.0.0.1:11111` is listening.

## Run the data and scan pipeline

```powershell
python scripts/run_pipeline.py
```

## Run the Web dashboard

```powershell
python scripts/run_web.py
```

Open `http://127.0.0.1:8765` in a browser.

## Market-data limitations

Availability depends on the market-data permissions of the logged-in moomoo account.
The current OpenD response indicates that market data is unavailable for OTC symbols
MRAI, ITHR, and SNHO. The importer records the error and continues with other symbols.
