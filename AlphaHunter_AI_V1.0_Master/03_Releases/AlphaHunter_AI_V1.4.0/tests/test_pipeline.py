from __future__ import annotations

from pathlib import Path
import sqlite3

from app.backup import backup_database
from app.pipeline import CommandResult, PipelineStage, default_stages, run_pipeline


ROOT = Path(__file__).resolve().parents[1]


def initialized_db(path: Path) -> Path:
    with sqlite3.connect(path) as conn:
        conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return path


def test_signal_outcome_stage_is_enabled():
    stage = next(
        item for item in default_stages("2026-08-01")
        if item.name == "SIGNAL_OUTCOMES"
    )

    assert stage.enabled
    assert stage.command[-3:] == (
        "scripts/evaluate_signal_outcomes.py", "--as-of", "2026-08-01"
    )


def test_pipeline_records_success_and_configured_skip(tmp_path: Path):
    db_path = initialized_db(tmp_path / "pipeline.db")
    calls: list[tuple[str, ...]] = []

    def runner(command):
        calls.append(tuple(command))
        return CommandResult(0, "done", "")

    stages = (
        PipelineStage("ONE", 10, ("one",)),
        PipelineStage("FUTURE", 20, (), enabled=False, skip_reason="not implemented"),
    )
    result = run_pipeline(db_path, "2026-08-01", stages, runner=runner)

    assert result.status == "SUCCESS"
    assert calls == [("one",)]
    assert [row["status"] for row in result.stages] == ["SUCCESS", "SKIPPED"]
    assert result.stages[1]["message"] == "not implemented"


def test_failed_pipeline_resumes_without_rerunning_success(tmp_path: Path):
    db_path = initialized_db(tmp_path / "resume.db")
    stages = tuple(
        PipelineStage(name, order, (name.lower(),))
        for order, name in ((10, "ONE"), (20, "TWO"), (30, "THREE"))
    )
    first_calls: list[str] = []

    def failing_runner(command):
        first_calls.append(command[0])
        return CommandResult(1 if command[0] == "two" else 0, "", "failure")

    first = run_pipeline(db_path, "2026-08-01", stages, runner=failing_runner)
    assert first.status == "PARTIAL"
    assert first_calls == ["one", "two"]
    blocked = [row for row in first.stages if row["stage_name"] == "THREE"]
    assert blocked[0]["status"] == "SKIPPED"

    resumed_calls: list[str] = []

    def successful_runner(command):
        resumed_calls.append(command[0])
        return CommandResult(0, "recovered", "")

    resumed = run_pipeline(
        db_path, "2026-08-01", stages, resume=True, runner=successful_runner
    )
    assert resumed.pipeline_run_id == first.pipeline_run_id
    assert resumed.status == "SUCCESS"
    assert resumed_calls == ["two", "three"]
    two_attempts = [row for row in resumed.stages if row["stage_name"] == "TWO"]
    assert [row["status"] for row in two_attempts] == ["FAILED", "SUCCESS"]


def test_reported_child_failures_mark_pipeline_partial_but_continue(tmp_path: Path):
    db_path = initialized_db(tmp_path / "partial.db")
    calls: list[str] = []

    def runner(command):
        calls.append(command[0])
        output = (
            '{"status": "PARTIAL", "completed": 3, "failed": 0}'
            if command[0] == "one" else "done"
        )
        return CommandResult(0, output, "")

    stages = (
        PipelineStage("ONE", 10, ("one",)),
        PipelineStage("TWO", 20, ("two",)),
    )
    result = run_pipeline(db_path, "2026-08-01", stages, runner=runner)

    assert result.status == "PARTIAL"
    assert calls == ["one", "two"]
    assert [row["status"] for row in result.stages] == ["PARTIAL", "SUCCESS"]


def test_backup_is_readable_and_passes_integrity_check(tmp_path: Path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE sample(value TEXT)")
        conn.execute("INSERT INTO sample VALUES('kept')")

    result = backup_database(source, tmp_path / "backups")

    destination = Path(result.destination)
    assert destination.is_file()
    assert result.integrity_check == "ok"
    with sqlite3.connect(destination) as conn:
        assert conn.execute("SELECT value FROM sample").fetchone()[0] == "kept"
