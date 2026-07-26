# AlphaHunter AI V1.2.0

Release date: 2026-07-26

## Changes

- Added a searchable, filterable, paginated scan-target list.
- Set the scan-target default order to total score descending, price ascending, and ticker ascending.
- Added a unified signal list for signal history and trade signals, including an explicit empty state when no data exists.
- Added a stock detail view that explains each evaluation result, reason, weight, and score contribution.
- Added an interactive price-history chart to the ranking detail view.
- Price history is fetched from external market data rather than the internal SQLite daily-price table.
- External price retrieval prioritizes moomoo OpenD and falls back to Yahoo Finance, with a 15-minute in-memory cache.
- Added server-side endpoints for scan targets, signals, stock details, and externally sourced price history.
- Expanded automated dashboard coverage from 34 to 43 tests.

## Included database snapshot

- Latest scan: #6
- Maximum price: USD 10
- Eligible and evaluated stocks: 3,799
- Saved ranking rows: 20
- Signal history rows: 0
- Trade signal rows: 0
- Database integrity check: ok

## Run

1. Install dependencies with `python -m pip install -r requirements.txt`.
2. To prioritize moomoo data, start moomoo OpenD and confirm that `127.0.0.1:11111` is listening.
3. Start the dashboard with `python scripts/run_web.py`.
4. Open `http://127.0.0.1:8765`.

If OpenD is unavailable, the stock-detail price chart automatically attempts to use Yahoo Finance. External price retrieval requires an internet connection when using the fallback.
