"""SQLite. Перевірка власника — у самому запиті, а не в інструкції моделі.
Стан (state) і версія моделі (original_json) живуть у колонках: їх змінює лише сервер."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .errors import AppError
from .models import ReceiptOut

_NEW_COLUMNS = (
    ("state", "TEXT NOT NULL DEFAULT 'none'"),
    ("original_json", "TEXT"),
    ("idem_key", "TEXT"),
    ("confirmed_at", "TEXT"),
)
_SELECT = "SELECT id, result_json, state, original_json, created_at FROM receipts"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Repo:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,"
                             " created_at TEXT NOT NULL, result_json TEXT NOT NULL)")
            self._migrate()

    def _migrate(self) -> None:
        """База з ПР14–ПР16 не має нових колонок: додаємо їх, дані не втрачаються."""
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(receipts)")}
        for name, ddl in _NEW_COLUMNS:
            if name not in cols:
                self._db.execute(f"ALTER TABLE receipts ADD COLUMN {name} {ddl}")
                if name == "state":  # старі розпізнані чеки можна підтвердити
                    try:
                        self._db.execute("UPDATE receipts SET state='awaiting_confirmation'"
                                         " WHERE json_extract(result_json,'$.status')='ok'")
                    except sqlite3.OperationalError:
                        pass
        self._db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_receipts_idem ON receipts(owner_id, idem_key)"
                         " WHERE idem_key IS NOT NULL")

    @staticmethod
    def _out(row) -> ReceiptOut:
        r = ReceiptOut.model_validate_json(row[1])
        orig = json.loads(row[3]) if row[3] else None
        return r.model_copy(update={"id": row[0], "state": row[2], "edited": orig is not None,
                                    "original": orig, "created_at": row[4]})

    def save(self, owner_id: str, result: ReceiptOut, idem_key: str | None = None) -> str:
        rid = uuid.uuid4().hex[:12]
        state = "awaiting_confirmation" if result.status == "ok" else "none"
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO receipts (id, owner_id, created_at, result_json, state, idem_key) VALUES (?,?,?,?,?,?)",
                (rid, owner_id, _now(), result.model_copy(update={"id": rid}).model_dump_json(), state, idem_key))
        return rid

    def find_by_key(self, owner_id: str, idem_key: str) -> ReceiptOut | None:
        with self._lock:
            row = self._db.execute(_SELECT + " WHERE owner_id=? AND idem_key=?", (owner_id, idem_key)).fetchone()
        return self._out(row) if row else None

    def get(self, rid: str, owner_id: str) -> ReceiptOut:
        with self._lock:
            row = self._db.execute(_SELECT + " WHERE id=? AND owner_id=?", (rid, owner_id)).fetchone()
        if row is None:  # чужий і неіснуючий запис виглядають однаково
            raise AppError("not_found")
        return self._out(row)

    def list_for(self, owner_id: str, limit: int = 30) -> list[dict]:
        with self._lock:
            rows = self._db.execute(_SELECT + " WHERE owner_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                                    (owner_id, limit)).fetchall()
        out = []
        for row in rows:
            r = self._out(row)
            out.append({"id": r.id, "created_at": r.created_at, "status": r.status, "state": r.state,
                        "edited": r.edited, "merchant": r.merchant, "currency": r.currency,
                        "total": r.computed_total})
        return out

    def update(self, rid: str, owner_id: str, result: ReceiptOut) -> None:
        """Правка людини. Версія моделі зберігається один раз — при першій правці."""
        with self._lock, self._db:
            row = self._db.execute("SELECT result_json, original_json, state FROM receipts WHERE id=? AND owner_id=?",
                                   (rid, owner_id)).fetchone()
            if row is None:
                raise AppError("not_found")
            if row[2] != "awaiting_confirmation":
                raise AppError("conflict")
            original = row[1] or row[0]
            self._db.execute("UPDATE receipts SET result_json=?, original_json=? WHERE id=? AND owner_id=?",
                             (result.model_copy(update={"id": rid}).model_dump_json(), original, rid, owner_id))

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def confirm(self, rid: str, owner_id: str) -> ReceiptOut:
        """awaiting_confirmation → confirmed. Повторний виклик повертає той самий результат, дія не повторюється."""
        with self._lock, self._db:
            row = self._db.execute("SELECT state FROM receipts WHERE id=? AND owner_id=?", (rid, owner_id)).fetchone()
            if row is None:
                raise AppError("not_found")
            if row[0] == "none":
                raise AppError("conflict")
            if row[0] == "awaiting_confirmation":
                self._db.execute("UPDATE receipts SET state='confirmed', confirmed_at=? WHERE id=? AND owner_id=?"
                                 " AND state='awaiting_confirmation'", (_now(), rid, owner_id))
        return self.get(rid, owner_id)
