from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import sqlite3
import sys
from threading import Thread
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web"
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.etf_ranking import EtfDataError, etf_rankings_payload, refresh_etf_rankings
from app.market_data import MarketDataError, OperationCancelled
from app.scan_progress import ETF_SCAN_STAGES, ScanAlreadyRunning, ScanProgressRegistry
from app.schema_migrations import apply_schema_migrations
from app.web_dashboard import (
    MarketRefreshDecisionRequired,
    dashboard_payload,
    market_news_payload,
    run_scan,
    scan_targets_payload,
    signals_payload,
    stock_detail_payload,
    validate_thresholds,
)


scan_progress = ScanProgressRegistry(connection_factory=get_connection)
etf_scan_progress = ScanProgressRegistry(ETF_SCAN_STAGES)


def _run_refresh_job(
    job_id: str, thresholds, market_mode: str = "live",
    prior_market_error: str | None = None,
) -> None:
    try:
        with get_connection() as conn:
            payload = run_scan(
                conn,
                thresholds,
                refresh_market=True,
                market_mode=market_mode,
                prior_market_error=prior_market_error,
                progress=lambda stage, status, message=None: scan_progress.update(
                    job_id, stage, status, message
                ),
                cancel_check=lambda: scan_progress.is_cancelled(job_id),
            )
        scan_progress.complete(job_id, payload)
    except OperationCancelled:
        if not scan_progress.is_cancelled(job_id):
            scan_progress.cancel(job_id)
        scan_progress.persist_current(job_id)
    except MarketRefreshDecisionRequired as exc:
        scan_progress.await_action(job_id, str(exc), exc.metadata)
    except Exception as exc:
        scan_progress.fail(job_id, str(exc))


def _run_etf_refresh_job(job_id: str) -> None:
    try:
        with get_connection() as conn:
            payload = refresh_etf_rankings(
                conn,
                progress=lambda stage, status, message=None: etf_scan_progress.update(
                    job_id, stage, status, message
                ),
            )
        etf_scan_progress.complete(job_id, payload)
    except Exception as exc:
        etf_scan_progress.fail(job_id, str(exc))


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "AlphaHunterWeb/1.3.0"

    def _json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_file(self, relative: str) -> None:
        path = (WEB_ROOT / relative).resolve()
        if WEB_ROOT.resolve() not in path.parents and path != WEB_ROOT.resolve():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = path.read_bytes()
        content_type, _ = mimetypes.guess_type(path.name)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self._json({"status": "ok"})
            return
        if parsed.path == "/api/scan-targets/refresh-status":
            query = parse_qs(parsed.query)
            job = scan_progress.get(query.get("job_id", [None])[0])
            if job is None:
                self._json({"error": "再スキャンジョブが見つかりません"}, HTTPStatus.NOT_FOUND)
            else:
                self._json(job)
            return
        if parsed.path == "/api/etf-rankings/refresh-status":
            query = parse_qs(parsed.query)
            job = etf_scan_progress.get(query.get("job_id", [None])[0])
            if job is None:
                self._json({"error": "ETF再スキャンジョブが見つかりません"}, HTTPStatus.NOT_FOUND)
            else:
                self._json(job)
            return
        if parsed.path == "/api/etf-rankings":
            query = parse_qs(parsed.query)
            try:
                with get_connection() as conn:
                    payload = etf_rankings_payload(conn, query.get("market", [None])[0])
                self._json(payload)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/scan-results":
            query = parse_qs(parsed.query)
            as_of = query.get("as_of", [None])[0]
            raw_run_id = query.get("run_id", [None])[0]
            try:
                run_id = int(raw_run_id) if raw_run_id is not None else None
                with get_connection() as conn:
                    payload = dashboard_payload(conn, as_of, run_id)
                self._json(payload)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/scan-targets":
            query = parse_qs(parsed.query)
            try:
                page = int(query.get("page", ["1"])[0])
                page_size = int(query.get("page_size", ["50"])[0])
                with get_connection() as conn:
                    payload = scan_targets_payload(
                        conn,
                        page=page,
                        page_size=page_size,
                        search=query.get("search", [""])[0],
                        status=query.get("status", ["ALL"])[0].upper(),
                        sort=query.get("sort", ["net"])[0],
                        direction=query.get("direction", ["desc"])[0].lower(),
                    )
                self._json(payload)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/signals":
            query = parse_qs(parsed.query)
            try:
                page = int(query.get("page", ["1"])[0])
                page_size = int(query.get("page_size", ["50"])[0])
                with get_connection() as conn:
                    payload = signals_payload(
                        conn,
                        page=page,
                        page_size=page_size,
                        search=query.get("search", [""])[0],
                        signal_type=query.get("signal_type", ["ALL"])[0].upper(),
                        status=query.get("status", ["ALL"])[0].upper(),
                        source=query.get("source", ["ALL"])[0].upper(),
                        sort=query.get("sort", ["signal_time"])[0],
                        direction=query.get("direction", ["desc"])[0].lower(),
                    )
                self._json(payload)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/market-news":
            query = parse_qs(parsed.query)
            try:
                hours = int(query.get("hours", ["24"])[0])
                with get_connection() as conn:
                    payload = market_news_payload(conn, hours=hours)
                self._json(payload)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        path_parts = parsed.path.strip("/").split("/")
        if (
            len(path_parts) == 4
            and path_parts[:2] == ["api", "stocks"]
            and path_parts[3] == "detail"
        ):
            query = parse_qs(parsed.query)
            try:
                stock_id = int(path_parts[2])
                days = int(query.get("days", ["90"])[0])
                with get_connection() as conn:
                    payload = stock_detail_payload(
                        conn,
                        stock_id,
                        as_of=query.get("as_of", [None])[0],
                        score_date=query.get("score_date", [None])[0],
                        days=days,
                    )
                self._json(payload)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path in {"/", "/index.html"}:
            self._serve_file("index.html")
            return
        self._serve_file(parsed.path.lstrip("/"))

    def do_POST(self) -> None:
        request_path = urlparse(self.path).path
        if request_path == "/api/scan-targets/refresh-action":
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
                values = json.loads(self.rfile.read(content_length).decode("utf-8"))
                job_id = str(values.get("job_id", "")).strip()
                action = str(values.get("action", "")).strip().lower()
                if action not in {"retry", "stored", "news_only", "cancel"}:
                    raise ValueError("invalid refresh action")
                job = scan_progress.get(job_id)
                if not job:
                    self._json({"error": "scan job was not found"}, HTTPStatus.NOT_FOUND)
                    return
                if action == "cancel":
                    cancelled = scan_progress.cancel(job_id)
                    Thread(
                        target=scan_progress.persist_current,
                        args=(job_id,),
                        daemon=True,
                        name=f"scan-cancel-save-{job_id[:8]}",
                    ).start()
                    self._json(cancelled)
                    return
                thresholds = validate_thresholds(job.get("metadata", {}).get("thresholds", {}))
                market_error = job.get("metadata", {}).get("market_error")
                resumed = scan_progress.prepare_resume(job_id, action)
                Thread(
                    target=_run_refresh_job,
                    args=(job_id, thresholds, "live" if action == "retry" else action, market_error),
                    daemon=True,
                    name=f"scan-resume-{job_id[:8]}",
                ).start()
                self._json(resumed, HTTPStatus.ACCEPTED)
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if request_path == "/api/etf-rankings/refresh":
            try:
                try:
                    job = etf_scan_progress.create()
                except ScanAlreadyRunning as exc:
                    self._json(exc.job, HTTPStatus.ACCEPTED)
                    return
                Thread(
                    target=_run_etf_refresh_job,
                    args=(job["job_id"],),
                    daemon=True,
                    name=f"etf-refresh-{job['job_id'][:8]}",
                ).start()
                self._json(job, HTTPStatus.ACCEPTED)
            except (ValueError, OSError, sqlite3.Error, EtfDataError, MarketDataError) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if request_path != "/api/scan-targets/refresh":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length > 65_536:
                self._json({"error": "request body is too large"}, HTTPStatus.BAD_REQUEST)
                return
            raw_body = self.rfile.read(content_length) if content_length else b"{}"
            values = json.loads(raw_body.decode("utf-8"))
            if not isinstance(values, dict):
                raise ValueError("request body must be an object")
            thresholds = validate_thresholds(values)
            try:
                job = scan_progress.create(
                    {"thresholds": {"max_price": thresholds.max_price}}
                )
            except ScanAlreadyRunning as exc:
                self._json(exc.job, HTTPStatus.ACCEPTED)
                return
            Thread(
                target=_run_refresh_job,
                args=(job["job_id"], thresholds),
                daemon=True,
                name=f"scan-refresh-{job['job_id'][:8]}",
            ).start()
            self._json(job, HTTPStatus.ACCEPTED)
        except (
            ValueError,
            OSError,
            json.JSONDecodeError,
            sqlite3.Error,
            MarketDataError,
        ) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        print(f"[web] {self.address_string()} - {format % args}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the AlphaHunter dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with get_connection() as conn:
        apply_schema_migrations(conn)
    scan_progress.recover_interrupted()
    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f"AlphaHunter dashboard: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
