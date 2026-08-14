from pathlib import Path
import argparse
import sys
from datetime import date

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser()
    p.add_argument("--as-of", default=date.today().isoformat())
    p.add_argument("--top", type=int, default=settings.top_n)
    p.add_argument("--min-alpha", type=float, default=0.0)
    p.add_argument("--max-risk", type=float, default=100.0)
    p.add_argument("--min-net", type=float, default=0.0)
    p.add_argument("--min-volume-score", type=float, default=0.0)
    p.add_argument("--min-technical-score", type=float, default=0.0)
    p.add_argument("--max-price", type=float)
    p.add_argument("--rating", action="append")
    p.add_argument("--ticker", action="append")
    p.add_argument("--save-signals", action="store_true")
    return p


def load_scan_rows(conn, args: argparse.Namespace):
    ratings = {r.upper() for r in (args.rating or [])}
    tickers = {t.upper() for t in (args.ticker or [])}
    rows = conn.execute(
        """
        WITH latest_score AS (
            SELECT stock_id, MAX(score_date) AS score_date
            FROM score_daily
            WHERE score_date <= ?
            GROUP BY stock_id
        ),
        latest_market AS (
            SELECT sd.*
            FROM stock_daily sd
            JOIN (
                SELECT stock_id, MAX(trade_date) AS trade_date
                FROM stock_daily
                WHERE trade_date <= ?
                GROUP BY stock_id
            ) lm ON lm.stock_id=sd.stock_id AND lm.trade_date=sd.trade_date
        )
        SELECT
            sm.stock_id,
            sm.ticker,
            sm.company_name,
            sm.security_type,
            sd.score_date,
            sd.alpha_score,
            sd.risk_score,
            sd.net_score,
            sd.rating,
            sd.volume_score,
            sd.technical_score,
            sd.explanation,
            lm.trade_date AS market_date,
            lm.close,
            lm.dollar_volume
        FROM latest_score ls
        JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        JOIN stock_master sm ON sm.stock_id=sd.stock_id
        JOIN scan_target st ON st.stock_id=sm.stock_id
        LEFT JOIN latest_market lm ON lm.stock_id=sd.stock_id
        WHERE sm.is_active=1
          AND (sm.delisted_date IS NULL OR sm.delisted_date > ?)
        ORDER BY sd.net_score DESC, sd.alpha_score DESC
        """,
        (args.as_of, args.as_of, args.as_of),
    ).fetchall()

    result = []
    for row in rows:
        if tickers and row["ticker"].upper() not in tickers:
            continue
        if ratings and row["rating"].upper() not in ratings:
            continue
        if float(row["alpha_score"] or 0) < args.min_alpha:
            continue
        if float(row["risk_score"] or 0) > args.max_risk:
            continue
        if float(row["net_score"] or 0) < args.min_net:
            continue
        if float(row["volume_score"] or 0) < args.min_volume_score:
            continue
        if float(row["technical_score"] or 0) < args.min_technical_score:
            continue
        if args.max_price is not None and row["close"] is not None:
            if float(row["close"]) > args.max_price:
                continue
        result.append(row)
    return result[: args.top]


def save_trade_signals(conn, rows, args: argparse.Namespace) -> int:
    signal_time = f"{args.as_of}T00:00:00+00:00"
    current_stock_ids = [int(row["stock_id"]) for row in rows]
    if current_stock_ids:
        placeholders = ",".join("?" for _ in current_stock_ids)
        conn.execute(
            f"""
            UPDATE trade_signal SET status='SUPERSEDED'
            WHERE date(signal_time)=date(?) AND signal_type LIKE 'SCAN_%'
              AND status='OPEN' AND stock_id NOT IN ({placeholders})
            """,
            (signal_time, *current_stock_ids),
        )
    written = 0
    for row in rows:
        signal_type = f"SCAN_{row['rating']}"
        reason = (
            f"Scan {args.as_of}: alpha>={args.min_alpha}, risk<={args.max_risk}, "
            f"net>={args.min_net}; score_date={row['score_date']}, "
            f"market_date={row['market_date']}."
        )
        exists = conn.execute(
            """
            SELECT signal_id FROM trade_signal
            WHERE stock_id=? AND signal_type=? AND date(signal_time)=date(?)
            LIMIT 1
            """,
            (row["stock_id"], signal_type, signal_time),
        ).fetchone()
        if exists:
            conn.execute(
                """
                UPDATE trade_signal
                SET alpha_score=?,risk_score=?,trigger_reason=?,status='OPEN'
                WHERE signal_id=?
                """,
                (row["alpha_score"], row["risk_score"], reason, exists["signal_id"]),
            )
            continue
        conn.execute(
            """
            INSERT INTO trade_signal(
                stock_id, signal_time, signal_type, alpha_score, risk_score,
                suggested_position_pct, trigger_reason, status
            ) VALUES(?,?,?,?,?,?,?,'OPEN')
            """,
            (
                row["stock_id"],
                signal_time,
                signal_type,
                row["alpha_score"],
                row["risk_score"],
                None,
                reason,
            ),
        )
        written += 1
    return written


def main() -> None:
    args = parser().parse_args()
    with get_connection() as conn:
        rows = load_scan_rows(conn, args)
        saved = save_trade_signals(conn, rows, args) if args.save_signals else 0

    print(f"AlphaHunter AI Daily Scan - as_of={args.as_of}")
    print(
        "Rules: "
        f"alpha>={args.min_alpha}, risk<={args.max_risk}, net>={args.min_net}, "
        f"volume>={args.min_volume_score}, technical>={args.min_technical_score}, "
        f"max_price={args.max_price if args.max_price is not None else 'N/A'}"
    )
    print("=" * 72)
    if not rows:
        print("No scan targets matched. Refresh the target list, generate scores, or relax thresholds.")
        return

    for rank, row in enumerate(rows, start=1):
        print(
            f"{rank:>2}. {row['ticker']:<7} "
            f"Alpha {row['alpha_score']:>6.2f} | "
            f"Risk {row['risk_score']:>6.2f} | "
            f"Net {row['net_score']:>6.2f} | "
            f"{row['rating']:<9} | "
            f"Close {float(row['close'] or 0):>7.2f} | "
            f"ScoreDate {row['score_date']}"
        )
    if args.save_signals:
        print(f"Saved trade_signal rows: {saved}")


if __name__ == "__main__":
    main()
