"""This eval's own ledger: every call reserved before it is sent and charged after, under one hard cap.

It is a separate sqlite file (data/instruction_eval/ledger.sqlite). It never
opens the build's ledger and never reads or changes the build cap. What counts
against the cap is every charge plus every open hold, checked inside one write
transaction, so calls in flight together cannot pass it.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent.ledger import price_usage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reserved_at TEXT NOT NULL,
    settled_at TEXT,
    job TEXT NOT NULL,
    held_usd REAL NOT NULL,
    usd REAL,
    estimated INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
);
"""


Prices = str | dict[str, float]  # a model config.py prices, or a price card


class CapReached(RuntimeError):
    """The next call could pass the cap, so it was not sent."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class EvalLedger:
    def __init__(self, path: Path, cap_usd: float) -> None:
        self.path = Path(path)
        self.cap_usd = cap_usd
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._write() as conn:
            conn.execute(_SCHEMA)

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=60, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    def reserve(self, job: str, prices: Prices, input_tokens: int, max_tokens: int) -> int:
        """Hold the most this call can cost, or raise CapReached with nothing held."""
        hold = price_usage(prices, {"input_tokens": input_tokens, "output_tokens": max_tokens})
        with self._write() as conn:
            used = conn.execute("SELECT COALESCE(SUM(COALESCE(usd, held_usd)), 0) FROM calls").fetchone()[0]
            if used + hold > self.cap_usd:
                raise CapReached(f"{used:.2f} USD is spent or held of {self.cap_usd} USD and the next call could "
                                 f"cost {hold:.2f} USD")
            cur = conn.execute("INSERT INTO calls (reserved_at, job, held_usd) VALUES (?, ?, ?)", (_now(), job, hold))
            return int(cur.lastrowid)

    def _settle(self, call: int, usd: float | None, note: str) -> float:
        """Close a hold once, at `usd`, or at the whole hold when the cost is unknown."""
        with self._write() as conn:
            row = conn.execute("SELECT held_usd, usd FROM calls WHERE id = ?", (call,)).fetchone()
            if row is None or row[1] is not None:
                raise ValueError(f"call {call} is not an open hold")
            final = row[0] if usd is None else usd
            conn.execute("UPDATE calls SET usd = ?, estimated = ?, note = ?, settled_at = ? WHERE id = ?",
                         (final, int(usd is None), note, _now(), call))
            return float(final)

    def charge(self, call: int, prices: Prices, usage: Mapping[str, Any] | None) -> float:
        """Charge the reported usage; a reply that reports none is charged its whole hold."""
        if not usage:
            return self._settle(call, None, "no usage reported, charged at the hold")
        return self._settle(call, price_usage(prices, dict(usage)), "")

    def charge_hold(self, call: int, note: str) -> float:
        """Charge the whole hold: the call may have been billed and its usage is unknown."""
        return self._settle(call, None, note)

    def release(self, call: int, note: str) -> None:
        """The API refused the call before doing any work, so it cost nothing."""
        self._settle(call, 0, note)

    def settle_orphans(self) -> int:
        """Charge every hold a killed run left open at its full amount; returns how many. Call only under the run lock."""
        with self._write() as conn:
            return conn.execute("UPDATE calls SET usd = held_usd, estimated = 1, settled_at = ?, "
                                "note = 'left open by a run that ended early, charged at the hold' "
                                "WHERE usd IS NULL", (_now(),)).rowcount

    def spent(self, prefix: str = "") -> float:
        """Charged so far, for the jobs whose key starts with `prefix`."""
        conn = sqlite3.connect(self.path, timeout=60)
        try:
            return float(conn.execute("SELECT COALESCE(SUM(usd), 0) FROM calls WHERE substr(job, 1, ?) = ?",
                                      (len(prefix), prefix)).fetchone()[0])
        finally:
            conn.close()
