from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from threading import Lock
from typing import Callable, ContextManager
from uuid import uuid4


SCAN_STAGES = (
    ("OPEND_CONNECTION", "OpenD接続", "接続確認と必要時の自動起動"),
    ("MARKET_UNIVERSE", "市場データ更新", "米国株ユニバースと現在値を取得"),
    ("TARGET_SELECTION", "スキャン対象選定", "閾値と取引状態から対象を更新"),
    ("PRELIMINARY_ALERTS", "急変リスク予備判定", "値動きと出来高から候補を抽出"),
    ("NEWS_SYNC", "ニュース・企業情報取得", "上位候補の材料と決算予定を取得"),
    ("FINAL_ALERTS", "急変リスク再判定", "取得した材料を反映して警告を更新"),
    ("TOP20_SAVE", "Top20保存", "ランキングとスキャン履歴を確定"),
)

ETF_SCAN_STAGES = (
    ("CONFIG_CHECK", "設定確認", "EODHDトークンとETFユニバースを確認"),
    ("OPEND_CONNECTION", "OpenD接続", "米国ETF取得用のOpenDを確認・起動"),
    ("US_MARKET_DATA", "米国ETF更新", "Moomooから価格と長期履歴を取得"),
    ("ETF_METADATA", "ETF固有情報更新", "EODHDから経費率・純資産・分類を取得"),
    ("JP_MARKET_DATA", "日本ETF更新", "EODHDから日本ETFの価格と履歴を取得"),
    ("RANKING_SAVE", "ランキング計算・保存", "収益・リスク・推奨指数を計算して保存"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ScanAlreadyRunning(RuntimeError):
    def __init__(self, job: dict):
        super().__init__("再スキャンは既に実行中です")
        self.job = job


class ScanProgressRegistry:
    def __init__(
        self,
        stages=SCAN_STAGES,
        connection_factory: Callable[[], ContextManager] | None = None,
        job_type: str = "SCAN",
    ) -> None:
        self._lock = Lock()
        self._jobs: dict[str, dict] = {}
        self._cancelled_ids: set[str] = set()
        self._latest_job_id: str | None = None
        self._stages = tuple(stages)
        self._connection_factory = connection_factory
        self._job_type = job_type

    def _persist(self, job: dict) -> None:
        if self._connection_factory is None:
            return
        with self._connection_factory() as conn:
            conn.execute(
                """
                INSERT INTO scan_job_state(
                    job_id,job_type,status,started_at,finished_at,updated_at,payload_json
                ) VALUES(?,?,?,?,?,CURRENT_TIMESTAMP,?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    finished_at=excluded.finished_at,
                    updated_at=CURRENT_TIMESTAMP,
                    payload_json=excluded.payload_json
                """,
                (
                    job["job_id"], self._job_type, job["status"],
                    job["started_at"], job["finished_at"],
                    json.dumps(job, ensure_ascii=False),
                ),
            )

    def _load(self, job_id: str | None = None) -> dict | None:
        if self._connection_factory is None:
            return None
        with self._connection_factory() as conn:
            if job_id:
                row = conn.execute(
                    "SELECT payload_json FROM scan_job_state WHERE job_id=? AND job_type=?",
                    (job_id, self._job_type),
                ).fetchone()
            else:
                row = conn.execute(
                    """SELECT payload_json FROM scan_job_state WHERE job_type=?
                       ORDER BY updated_at DESC LIMIT 1""",
                    (self._job_type,),
                ).fetchone()
        return json.loads(row[0]) if row else None

    def create(self, metadata: dict | None = None) -> dict:
        with self._lock:
            current = self._jobs.get(self._latest_job_id) if self._latest_job_id else self._load()
            if current and current["status"] in {"RUNNING", "AWAITING_ACTION"}:
                self._jobs[current["job_id"]] = current
                self._latest_job_id = current["job_id"]
                raise ScanAlreadyRunning(deepcopy(current))
            job_id = uuid4().hex
            job = {
                "job_id": job_id,
                "status": "RUNNING",
                "started_at": _now(),
                "finished_at": None,
                "message": "再スキャンを開始しました",
                "result": None,
                "metadata": metadata or {},
                "actions": [],
                "stages": [
                    {
                        "id": stage_id,
                        "label": label,
                        "description": description,
                        "status": "WAITING",
                        "message": None,
                        "started_at": None,
                        "finished_at": None,
                    }
                    for stage_id, label, description in self._stages
                ],
            }
            self._jobs[job_id] = job
            self._cancelled_ids.discard(job_id)
            self._latest_job_id = job_id
            self._persist(job)
            return deepcopy(job)

    def get(self, job_id: str | None = None) -> dict | None:
        with self._lock:
            target = job_id or self._latest_job_id
            job = self._jobs.get(target) if target else None
            if job is None:
                job = self._load(target)
                if job:
                    self._jobs[job["job_id"]] = job
                    self._latest_job_id = job["job_id"]
            return deepcopy(job) if job else None

    def update(self, job_id: str, stage_id: str, status: str, message: str | None = None) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] == "CANCELLED":
                return
            stage = next(item for item in job["stages"] if item["id"] == stage_id)
            stage["status"] = status
            stage["message"] = message
            if status == "RUNNING" and not stage["started_at"]:
                stage["started_at"] = _now()
            if status in {"COMPLETED", "PARTIAL", "FAILED", "SKIPPED", "CANCELLED"}:
                stage["finished_at"] = _now()
            job["message"] = message or stage["label"]
            self._persist(job)

    def await_action(self, job_id: str, error: str, metadata: dict | None = None) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] == "CANCELLED":
                return
            running = next((item for item in job["stages"] if item["status"] == "RUNNING"), None)
            if running:
                running["status"] = "FAILED"
                running["message"] = error
                running["finished_at"] = _now()
            job["status"] = "AWAITING_ACTION"
            job["message"] = error
            job["actions"] = ["retry", "stored", "news_only", "cancel"]
            if metadata:
                job["metadata"].update(metadata)
            self._persist(job)

    def prepare_resume(self, job_id: str, action: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id) or self._load(job_id)
            if not job:
                raise KeyError(job_id)
            if job["status"] != "AWAITING_ACTION":
                raise ValueError("job is not waiting for an action")
            for stage in job["stages"]:
                stage.update(status="WAITING", message=None, started_at=None, finished_at=None)
            job["status"] = "RUNNING"
            job["finished_at"] = None
            job["actions"] = []
            job["metadata"]["resume_action"] = action
            job["message"] = "処理を再開しました"
            self._jobs[job_id] = job
            self._cancelled_ids.discard(job_id)
            self._latest_job_id = job_id
            self._persist(job)
            return deepcopy(job)

    def cancel(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id) or self._load(job_id)
            if not job:
                raise KeyError(job_id)
            for stage in job["stages"]:
                if stage["status"] == "RUNNING":
                    stage.update(
                        status="CANCELLED",
                        message="Cancelled by user",
                        finished_at=_now(),
                    )
                elif stage["status"] == "WAITING":
                    stage.update(status="SKIPPED", message="ユーザーにより中止", finished_at=_now())
            job.update(
                status="CANCELLED", finished_at=_now(), actions=[],
                message="ユーザーにより処理を中止しました",
            )
            self._jobs[job_id] = job
            self._cancelled_ids.add(job_id)
            result = deepcopy(job)
        return result

    def persist_current(self, job_id: str) -> None:
        with self._lock:
            job = deepcopy(self._jobs[job_id])
        self._persist(job)

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            if job_id in self._cancelled_ids:
                return True
            job = self._jobs.get(job_id) or self._load(job_id)
            return bool(job and job.get("status") == "CANCELLED")

    def recover_interrupted(self) -> dict | None:
        with self._lock:
            job = self._load()
            if not job:
                return None
            self._jobs[job["job_id"]] = job
            self._latest_job_id = job["job_id"]
            if job["status"] == "CANCELLED":
                self._cancelled_ids.add(job["job_id"])
            if job["status"] == "RUNNING":
                job["status"] = "AWAITING_ACTION"
                job["message"] = "サーバー再起動で中断されました。再開方法を選択してください"
                job["actions"] = ["retry", "stored", "news_only", "cancel"]
                self._persist(job)
            return deepcopy(job)

    def complete(self, job_id: str, result: dict) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] == "CANCELLED":
                return
            has_partial = any(stage["status"] == "PARTIAL" for stage in job["stages"])
            job["status"] = "PARTIAL" if has_partial else "COMPLETED"
            job["finished_at"] = _now()
            job["message"] = "一部失敗を含めて再スキャンが完了しました" if has_partial else "再スキャンが完了しました"
            job["result"] = result
            job["actions"] = []
            self._persist(job)

    def fail(self, job_id: str, error: str) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] == "CANCELLED":
                return
            running = next((item for item in job["stages"] if item["status"] == "RUNNING"), None)
            if running:
                running.update(status="FAILED", message=error, finished_at=_now())
            for stage in job["stages"]:
                if stage["status"] == "WAITING":
                    stage.update(status="SKIPPED", message="前工程の失敗により未実施", finished_at=_now())
            job.update(status="FAILED", finished_at=_now(), message=error, actions=[])
            self._persist(job)
