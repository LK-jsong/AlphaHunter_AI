# AlphaHunter AI V1.3.0

Release date: 2026-07-29

## Changes

- Renamed the default dashboard to `Top20` and kept the latest 20 ranked stocks as the startup view.
- Added summary-card navigation: `新規追加` shows all stocks added by the latest scan and `評価完了` returns to Top20.
- Added a 24-hour market-news tab with duplicate grouping, affected industries, related tickers, impact scores, and positive/negative/neutral evaluation.
- Added clickable news summary cards and evaluation filtering.
- Open external news sources through Japanese translation by default.
- Added Alpaca, FMP, and moomoo OpenD news ingestion with fallback behavior.
- Added automatic moomoo OpenD startup support and information-pipeline scheduling helpers.
- Added a portable Windows startup batch that works both from the release folder and from the existing desktop installation.
- Expanded automated coverage to 61 passing tests.

## Included database snapshot

- Latest scan: #10 (`2026-07-29T11:50:57+00:00`)
- Maximum price: USD 100
- Eligible and evaluated stocks: 5,616
- Newly added stocks: 13
- Removed stocks: 418
- Saved Top20 rows: 20
- News items: 840
- Database integrity check: ok

## Run

1. Install Python 3.11 or later.
2. Install dependencies with `python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and configure the required external-service credentials.
4. Double-click `AlphaHunter_AI_Release_Start.bat`, or run `python scripts/run_web.py --port 8766`.
5. Open `http://127.0.0.1:8766`. Port 8765 is reserved for the development version.

The release archive intentionally excludes `.env`, virtual environments, caches, database journals, and other secrets or temporary files.
