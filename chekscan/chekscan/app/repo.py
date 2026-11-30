"""SQLite. Перевірка власника — у самому запиті, а не в інструкції моделі."""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .errors import AppError
from .models import ReceiptOut


class Repo:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,"
                         " created_at TEXT NOT NULL, result_json TEXT NOT NULL)")

    def save(self, owner_id: str, result: ReceiptOut) -> str:
        rid = uuid.uuid4().hex[:12]
        with self._lock, self._db:
            self._db.execute("INSERT INTO receipts VALUES (?,?,?,?)", (
                rid, owner_id, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                result.model_copy(update={"id": rid}).model_dump_json()))
        return rid

    def get(self, rid: str, owner_id: str) -> ReceiptOut:
        with self._lock:
            row = self._db.execute("SELECT result_json FROM receipts WHERE id=? AND owner_id=?",
                                   (rid, owner_id)).fetchone()
        if row is None:  # чужий і неіснуючий запис виглядають однаково
            raise AppError("not_found")
        return ReceiptOut.model_validate_json(row[0])
