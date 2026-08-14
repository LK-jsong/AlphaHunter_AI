# Knowledge Graph Engine V1.0

## Purpose

The engine creates a local, explainable graph from AlphaHunter's SQLite data. It does not require a separate graph database.

## Entity types

- `COMPANY`: stock master records
- `EVENT`: event intelligence results
- `FILING`: SEC filings
- `PERSON`: Form 4 reporting owners
- `CASE`: historical case snapshots

## Relation types

- `HAS_EVENT`: company to event
- `FILED`: company to SEC filing
- `DISCLOSES`: SEC filing to extracted event
- `INSIDER_OF`: person to company
- `TRANSACTED`: person to company transaction
- `ABOUT`: historical case to company
- `SIMILAR_TO`: current company to the company represented by a similar case

Every time-dependent relation records `valid_from`. A build with `--as-of` excludes information that was not yet available, reducing look-ahead bias.

## Usage

```powershell
python scripts/init_db.py
python scripts/build_knowledge_graph.py --as-of 2026-07-22
python scripts/knowledge_graph_report.py --ticker MRAI --depth 2
```

Limit a report to selected relationships:

```powershell
python scripts/knowledge_graph_report.py --ticker MRAI --relation HAS_EVENT --relation FILED
```
