from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import sqlite3
import subprocess
import sys
from typing import Callable, Sequence

from app.config import Settings, settings
from app.schema_migrations import apply_schema_migrations
from app.sec_operations import sec_readiness


@dataclass(frozen=True)
class PipelineStage:
    name: str
    order: int
    command: tuple[str, ...]
    count_table: str | None = None
    enabled: bool = True
    skip_reason: str | None = None


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True)
class PipelineResult:
    pipeline_run_id: int
    run_date: str
    status: str
    stages: tuple[dict, ...]

    def to_dict(self) -> dict:
        return asdict(self)


Runner = Callable[[Sequence[str]], CommandResult | subprocess.CompletedProcess[str]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sec_is_configured(config: Settings = settings) -> bool:
    return sec_readiness(config.sec_user_agent).configured


def default_stages(
    run_date: str,
    history_limit: int | None = None,
    config: Settings = settings,
    skip_backup: bool = False,
) -> tuple[PipelineStage, ...]:
    python = sys.executable
    limit = history_limit if history_limit is not None else config.market_history_limit
    sec_ready = sec_is_configured(config)
    sec_reason = None if sec_ready else "SEC_USER_AGENTに実在する連絡先が未設定"
    future = "後続の実装Stepで有効化予定"
    return (
        PipelineStage("MARKET_UNIVERSE", 10, (python, "scripts/sync_moomoo_universe.py", "--as-of", run_date), "stock_master"),
        PipelineStage("SCAN_TARGETS", 20, (python, "scripts/update_scan_targets.py", "--as-of", run_date), "scan_target"),
        PipelineStage("DAILY_HISTORY", 30, (python, "scripts/sync_daily_history.py", "--as-of", run_date, "--limit", str(limit)), "stock_daily"),
        PipelineStage("SEC_FILINGS", 40, (python, "scripts/run_information_pipeline.py", "--as-of", run_date, "--skip-news"), "sec_filing", sec_ready, sec_reason),
        PipelineStage("NEWS", 50, (python, "scripts/run_information_pipeline.py", "--as-of", run_date, "--skip-sec"), "news_item"),
        PipelineStage("FINANCIAL_FACTS", 60, (python, "scripts/sync_companyfacts.py", "--scan-targets", "--max-stocks", str(config.financial_sync_stock_limit)), "financial_fact", sec_ready, sec_reason),
        PipelineStage("FINANCIAL_ANALYSIS", 70, (python, "scripts/analyze_financials.py", "--scan-targets", "--max-stocks", str(config.financial_sync_stock_limit), "--as-of", run_date), "financial_analysis", sec_ready, sec_reason),
        PipelineStage("FEATURE_SCORING", 80, (python, "scripts/recalculate_scores.py", "--scan-targets", "--as-of", run_date), "score_daily"),
        PipelineStage("FINANCIAL_SCORING", 90, (python, "scripts/recalculate_scores.py", "--scan-targets", "--as-of", run_date), "score_daily", sec_ready, sec_reason),
        PipelineStage("ALERTS_TOP20", 100, (python, "scripts/finalize_daily_scan.py", "--as-of", run_date), "scan_run_result"),
        PipelineStage("SIGNALS", 110, (python, "scripts/run_daily_scan.py", "--as-of", run_date, "--save-signals"), "trade_signal"),
        PipelineStage("SIGNAL_OUTCOMES", 120, (python, "scripts/evaluate_signal_outcomes.py", "--as-of", run_date), "signal_outcome"),
        PipelineStage("REPORTS", 130, (), None, False, future),
        PipelineStage("NOTIFICATIONS", 140, (), None, False, future),
        PipelineStage("DB_BACKUP", 150, (python, "scripts/backup_database.py"), None, not skip_backup, "--skip-backupが指定されたため" if skip_backup else None),
    )


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _default_runner(command: Sequence[str]) -> CommandResult:
    environment = os.environ.copy()
    environment["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        list(command), capture_output=True, text=True, encoding="utf-8",
        errors="replace", check=False, env=environment,
    )
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


def _table_count(conn: sqlite3.Connection, table: str | None) -> int:
    if not table:
        return 0
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not exists:
        return 0
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def _message(stdout: str, stderr: str, limit: int = 4000) -> str:
    value = "\n".join(part.strip() for part in (stdout, stderr) if part.strip())
    return value[-limit:] if value else "Completed"


def _reported_partial(stdout: str) -> bool:
    matches = re.findall(r'"failed"\s*:\s*(\d+)', stdout)
    has_failures = max((int(value) for value in matches), default=0) > 0
    reports_partial = bool(
        re.search(r'"status"\s*:\s*"PARTIAL"', stdout, re.IGNORECASE)
    )
    return has_failures or reports_partial


def _latest_stage_rows(conn: sqlite3.Connection, pipeline_run_id: int) -> dict[str, sqlite3.Row]:
    rows = conn.execute(
        """
        SELECT jr.* FROM job_run jr
        JOIN (
            SELECT stage_name, MAX(attempt_no) AS attempt_no
            FROM job_run WHERE pipeline_run_id=? GROUP BY stage_name
        ) latest ON latest.stage_name=jr.stage_name
                AND latest.attempt_no=jr.attempt_no
        WHERE jr.pipeline_run_id=?
        """,
        (pipeline_run_id, pipeline_run_id),
    ).fetchall()
    return {str(row["stage_name"]): row for row in rows}


def run_pipeline(
    db_path: Path,
    run_date: str,
    stages: Sequence[PipelineStage],
    *,
    resume: bool = False,
    runner: Runner | None = None,
) -> PipelineResult:
    db_path = db_path.resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    runner = runner or _default_runner

    with _connect(db_path) as conn:
        apply_schema_migrations(conn)
        if resume:
            existing = conn.execute(
                """
                SELECT pipeline_run_id FROM pipeline_run
                WHERE run_date=? AND status IN ('FAILED','PARTIAL')
                ORDER BY pipeline_run_id DESC LIMIT 1
                """,
                (run_date,),
            ).fetchone()
            if not existing:
                raise ValueError(f"再開可能なパイプラインがありません: {run_date}")
            pipeline_run_id = int(existing[0])
            conn.execute(
                """UPDATE pipeline_run SET status='RUNNING', finished_at=NULL,
                   current_stage=NULL, message='Resumed' WHERE pipeline_run_id=?""",
                (pipeline_run_id,),
            )
        else:
            cursor = conn.execute(
                "INSERT INTO pipeline_run(run_date,status) VALUES(?,'RUNNING')",
                (run_date,),
            )
            pipeline_run_id = int(cursor.lastrowid)
        conn.commit()

    succeeded = 0
    partial_seen = False
    failed_stage: str | None = None
    for stage in sorted(stages, key=lambda item: item.order):
        with _connect(db_path) as conn:
            previous = _latest_stage_rows(conn, pipeline_run_id).get(stage.name)
            if resume and previous and previous["status"] in ("SUCCESS", "SKIPPED"):
                if not str(previous["message"] or "").startswith("Blocked by failed stage"):
                    if previous["status"] == "SUCCESS":
                        succeeded += 1
                    continue
            attempt = int(previous["attempt_no"]) + 1 if previous else 1
            before = _table_count(conn, stage.count_table)
            now = _utc_now()
            cursor = conn.execute(
                """
                INSERT INTO job_run(
                    pipeline_run_id,stage_name,stage_order,attempt_no,job_name,
                    started_at,status,rows_read,rows_written,message
                ) VALUES(?,?,?,?,?,?,?,0,0,?)
                """,
                (
                    pipeline_run_id, stage.name, stage.order, attempt,
                    f"daily_pipeline:{stage.name}", now,
                    "SKIPPED" if not stage.enabled else "RUNNING",
                    stage.skip_reason if not stage.enabled else None,
                ),
            )
            job_run_id = int(cursor.lastrowid)
            conn.execute(
                "UPDATE pipeline_run SET current_stage=? WHERE pipeline_run_id=?",
                (stage.name, pipeline_run_id),
            )
            if not stage.enabled:
                conn.execute(
                    "UPDATE job_run SET finished_at=? WHERE job_run_id=?",
                    (now, job_run_id),
                )
            conn.commit()
        if not stage.enabled:
            continue

        try:
            completed = runner(stage.command)
            returncode = int(completed.returncode)
            stdout = str(completed.stdout or "")
            stderr = str(completed.stderr or "")
        except Exception as exc:
            returncode, stdout, stderr = 1, "", f"{type(exc).__name__}: {exc}"

        with _connect(db_path) as conn:
            after = _table_count(conn, stage.count_table)
            reported_partial = _reported_partial(stdout)
            status = (
                "FAILED" if returncode != 0 else
                "PARTIAL" if reported_partial else
                "SUCCESS"
            )
            conn.execute(
                """
                UPDATE job_run SET finished_at=?,status=?,rows_read=?,rows_written=?,message=?
                WHERE job_run_id=?
                """,
                (
                    _utc_now(), status, before, max(0, after - before),
                    _message(stdout, stderr), job_run_id,
                ),
            )
            conn.commit()
        if returncode != 0:
            failed_stage = stage.name
            break
        if status == "PARTIAL":
            partial_seen = True
        succeeded += 1

    if failed_stage:
        for stage in sorted(stages, key=lambda item: item.order):
            with _connect(db_path) as conn:
                if _latest_stage_rows(conn, pipeline_run_id).get(stage.name):
                    continue
                now = _utc_now()
                conn.execute(
                    """
                    INSERT INTO job_run(
                        pipeline_run_id,stage_name,stage_order,attempt_no,job_name,
                        started_at,finished_at,status,message
                    ) VALUES(?,?,?,?,?,?,?,'SKIPPED',?)
                    """,
                    (
                        pipeline_run_id, stage.name, stage.order, 1,
                        f"daily_pipeline:{stage.name}", now, now,
                        f"Blocked by failed stage {failed_stage}",
                    ),
                )
                conn.commit()

    final_status = (
        "PARTIAL" if (failed_stage and succeeded) or partial_seen else
        "FAILED" if failed_stage else
        "SUCCESS"
    )
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE pipeline_run SET finished_at=?,status=?,current_stage=NULL,message=?
            WHERE pipeline_run_id=?
            """,
            (
                _utc_now(), final_status,
                f"Failed at {failed_stage}" if failed_stage else
                "Completed with partial stages" if partial_seen else "Completed",
                pipeline_run_id,
            ),
        )
        conn.commit()
        rows = conn.execute(
            """
            SELECT stage_name,stage_order,attempt_no,status,rows_read,rows_written,message
            FROM job_run WHERE pipeline_run_id=?
            ORDER BY stage_order,attempt_no
            """,
            (pipeline_run_id,),
        ).fetchall()
        stage_results = tuple(dict(row) for row in rows)
    return PipelineResult(pipeline_run_id, run_date, final_status, stage_results)
