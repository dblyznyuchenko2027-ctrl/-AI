"""Денний ліміт викликів і витрат із необов’язковим SQLite persistence."""
from __future__ import annotations

import math
import sqlite3
import threading
from datetime import date
from pathlib import Path

from .errors import AppError


class Budget:
    def __init__(
        self,
        max_usd: float,
        max_calls: int,
        today=date.today,
        db_path: str | None = None,
    ):
        self.max_usd = float(max_usd)
        self.max_calls = int(max_calls)
        self._today = today
        self._day = today()
        self.calls = 0
        self.usd = 0.0
        self._lock = threading.Lock()
        self._db_path = db_path
        self._db: sqlite3.Connection | None = None

        if db_path:
            if db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(db_path, check_same_thread=False, timeout=30)
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS budget_usage (
                    day TEXT PRIMARY KEY,
                    calls INTEGER NOT NULL DEFAULT 0,
                    usd REAL NOT NULL DEFAULT 0
                )
            """)
            self._db.commit()
            self._load()

    def _load(self) -> None:
        assert self._db is not None
        day = self._today()
        row = self._db.execute(
            "SELECT calls, usd FROM budget_usage WHERE day = ?", (day.isoformat(),)
        ).fetchone()
        self._day = day
        self.calls, self.usd = row if row else (0, 0.0)

    def _rollover(self) -> None:
        if self._today() != self._day:
            if self._db is None:
                self._day, self.calls, self.usd = self._today(), 0, 0.0
            else:
                self._load()

    def reserve(self) -> None:
        """Резервує одну спробу до звернення до платного провайдера."""
        with self._lock:
            self._rollover()
            if self._db is None:
                if self.calls >= self.max_calls or self.usd >= self.max_usd:
                    raise AppError("budget", detail=f"calls={self.calls} usd={self.usd:.4f}")
                self.calls += 1
                return

            day = self._day.isoformat()
            with self._db:
                self._db.execute(
                    "INSERT OR IGNORE INTO budget_usage(day, calls, usd) VALUES (?, 0, 0)",
                    (day,),
                )
                calls, usd = self._db.execute(
                    "SELECT calls, usd FROM budget_usage WHERE day = ?", (day,)
                ).fetchone()
                if calls >= self.max_calls or usd >= self.max_usd:
                    self.calls, self.usd = calls, usd
                    raise AppError("budget", detail=f"calls={calls} usd={usd:.4f}")
                self._db.execute(
                    "UPDATE budget_usage SET calls = calls + 1 WHERE day = ?", (day,)
                )
                self.calls, self.usd = calls + 1, usd

    def add_cost(self, usd: float) -> None:
        value = float(usd)
        if not math.isfinite(value) or value < 0:
            raise ValueError("usd must be a finite non-negative number")
        with self._lock:
            self._rollover()
            if self._db is None:
                self.usd += value
                return
            day = self._day.isoformat()
            with self._db:
                self._db.execute(
                    "INSERT OR IGNORE INTO budget_usage(day, calls, usd) VALUES (?, 0, 0)",
                    (day,),
                )
                self._db.execute(
                    "UPDATE budget_usage SET usd = usd + ? WHERE day = ?", (value, day)
                )
                self.calls, self.usd = self._db.execute(
                    "SELECT calls, usd FROM budget_usage WHERE day = ?", (day,)
                ).fetchone()

    def usage(self) -> dict:
        with self._lock:
            self._rollover()
            if self._db is not None:
                row = self._db.execute(
                    "SELECT calls, usd FROM budget_usage WHERE day = ?",
                    (self._day.isoformat(),),
                ).fetchone()
                self.calls, self.usd = row if row else (0, 0.0)
            return {
                "calls": self.calls,
                "max_calls": self.max_calls,
                "usd": round(self.usd, 4),
                "max_usd": self.max_usd,
            }

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
