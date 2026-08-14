from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class BackupResult:
    source: str
    destination: str
    size_bytes: int
    integrity_check: str

    def to_dict(self) -> dict[str, str | int]:
        return asdict(self)


def backup_database(source: Path, backup_dir: Path) -> BackupResult:
    """Create a consistent SQLite backup while the source may be in use."""
    source = source.resolve()
    backup_dir = backup_dir.resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Database not found: {source}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = backup_dir / f"{source.stem}_{stamp}{source.suffix}"

    with sqlite3.connect(source) as source_conn, sqlite3.connect(destination) as dest_conn:
        source_conn.backup(dest_conn)
        integrity = str(dest_conn.execute("PRAGMA integrity_check").fetchone()[0])
    if integrity.lower() != "ok":
        raise RuntimeError(f"Backup integrity check failed: {integrity}")
    return BackupResult(
        source=str(source),
        destination=str(destination),
        size_bytes=destination.stat().st_size,
        integrity_check=integrity,
    )
