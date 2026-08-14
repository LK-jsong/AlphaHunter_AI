# AlphaHunter AI V1.1.1

Release date: 2026-07-25

## Changes

- The scan admission threshold is now maximum price only.
- Removed minimum dollar volume, minimum market capitalization, and market-data age from scan admission.
- Added full US stock-universe retrieval through the moomoo OpenD stock screener.
- Added OpenD screener pagination, rate-limit handling, and a fast unavailable-service check.
- All eligible US stocks are scored before the Top 20 is selected.
- Exactly 20 ranking rows are stored in each completed scan history when at least 20 candidates exist.
- Dashboard result filters default to no risk or liquidity restriction, so the initial ranking shows the full Top 20.
- The dashboard threshold form now contains only maximum price.

## Included database snapshot

- Latest scan: #5
- Maximum price: USD 10
- Eligible and evaluated stocks: 3,799
- Saved ranking rows: 20
- Data provider: moomoo OpenD

## Run

1. Start moomoo OpenD and confirm that `127.0.0.1:11111` is listening.
2. Install dependencies with `python -m pip install -r requirements.txt`.
3. Start the dashboard with `python scripts/run_web.py`.
4. Open `http://127.0.0.1:8765`.

The first full-market rescan can take several minutes because the OpenD stock
screener permits at most 10 calls per 30 seconds.
