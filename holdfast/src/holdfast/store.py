"""Keep finished runs in one small SQLite file."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .runner import final_phase


def default_path() -> Path:
    return Path(os.environ.get("HOLDFAST_HOME") or Path.home() / ".holdfast") / "history.db"


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, started TEXT, label TEXT, verdict TEXT,"
                " rate REAL, report TEXT)"
            )

    def save(self, run_id: str, report: dict[str, Any]) -> None:
        rate = report[final_phase(report)]["summary"]["attacks"]["rate"]
        row = (run_id, report["started"], report["config"]["label"], report["verdict"], rate, json.dumps(report))
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?)", row)

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT report FROM runs WHERE id=?", (run_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, started, label, verdict, rate FROM runs ORDER BY started DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(zip(("id", "started", "label", "verdict", "rate"), row, strict=True)) for row in rows]

    def delete(self, run_id: str) -> bool:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM runs WHERE id=?", (run_id,)).rowcount > 0

    def close(self) -> None:
        self._db.close()
