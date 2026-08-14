from __future__ import annotations

from contextlib import contextmanager
import sqlite3

import pytest

from app.scan_progress import ScanAlreadyRunning, ScanProgressRegistry


def test_progress_registry_tracks_stage_completion_and_result():
    registry = ScanProgressRegistry()
    job = registry.create()
    registry.update(job["job_id"], "OPEND_CONNECTION", "RUNNING", "connecting")
    registry.update(job["job_id"], "OPEND_CONNECTION", "COMPLETED", "connected")
    registry.complete(job["job_id"], {"run_id": 12})

    current = registry.get(job["job_id"])
    assert current["status"] == "COMPLETED"
    assert current["result"] == {"run_id": 12}
    assert current["stages"][0]["status"] == "COMPLETED"
    assert current["stages"][1]["status"] == "WAITING"


def test_progress_registry_prevents_concurrent_scan_and_marks_failure():
    registry = ScanProgressRegistry()
    job = registry.create()
    with pytest.raises(ScanAlreadyRunning):
        registry.create()

    registry.update(job["job_id"], "MARKET_UNIVERSE", "RUNNING", "loading")
    registry.fail(job["job_id"], "OpenD error")
    failed = registry.get(job["job_id"])

    assert failed["status"] == "FAILED"
    assert failed["stages"][1]["status"] == "FAILED"
    assert all(
        stage["status"] != "WAITING" for stage in failed["stages"]
    )


def test_progress_registry_reports_partial_completion():
    registry = ScanProgressRegistry()
    job = registry.create()
    registry.update(job["job_id"], "NEWS_SYNC", "RUNNING")
    registry.update(job["job_id"], "NEWS_SYNC", "PARTIAL", "1件失敗")
    registry.complete(job["job_id"], {"run_id": 3})

    assert registry.get(job["job_id"])["status"] == "PARTIAL"


def test_progress_registry_cancels_running_stage_and_ignores_late_completion():
    registry = ScanProgressRegistry()
    job = registry.create()
    registry.update(job["job_id"], "MARKET_UNIVERSE", "RUNNING", "loading")

    cancelled = registry.cancel(job["job_id"])
    registry.update(job["job_id"], "MARKET_UNIVERSE", "COMPLETED", "late")
    registry.complete(job["job_id"], {"run_id": 99})

    current = registry.get(job["job_id"])
    assert cancelled["status"] == "CANCELLED"
    assert registry.is_cancelled(job["job_id"])
    assert current["status"] == "CANCELLED"
    assert current["result"] is None
    assert current["stages"][1]["status"] == "CANCELLED"


def test_progress_registry_persists_decision_and_resumes_after_restart():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE scan_job_state(
            job_id TEXT PRIMARY KEY, job_type TEXT NOT NULL, status TEXT NOT NULL,
            started_at TEXT NOT NULL, finished_at TEXT, updated_at TEXT,
            payload_json TEXT NOT NULL)"""
    )

    @contextmanager
    def factory():
        yield conn
        conn.commit()

    first = ScanProgressRegistry(connection_factory=factory)
    job = first.create({"thresholds": {"max_price": 100}})
    first.update(job["job_id"], "MARKET_UNIVERSE", "RUNNING")
    first.await_action(
        job["job_id"], "market failed",
        {"freshness": {"usable": True, "business_days_old": 1}},
    )

    restored = ScanProgressRegistry(connection_factory=factory)
    waiting = restored.get(job["job_id"])
    assert waiting["status"] == "AWAITING_ACTION"
    assert waiting["actions"] == ["retry", "stored", "news_only", "cancel"]

    resumed = restored.prepare_resume(job["job_id"], "stored")
    assert resumed["status"] == "RUNNING"
    assert resumed["metadata"]["resume_action"] == "stored"
    assert resumed["stages"][1]["status"] == "WAITING"
