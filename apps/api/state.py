"""Durable API state in SQLite: live feed items (replayed on startup) and rate-limit hits.

The desk itself is rebuilt from the data snapshot on every start; everything users add through `POST /feed`
is stored here and re-applied in order, so a restart or redeploy reproduces the same forecasts and the same
quarantine. Rate-limit hits live here too, so limits survive restarts and hold across processes on one host.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

from lumen.config import ROOT
from lumen.schemas import FeedItem

STATE_DB = Path(os.getenv("LUMEN_STATE_DB", ROOT / "data" / "processed" / "state.sqlite"))


class State:
    def __init__(self, path: Path = STATE_DB) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS feed (seq INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT UNIQUE, "
            "received REAL, item TEXT)"
        )
        self._con.execute("CREATE TABLE IF NOT EXISTS hits (client TEXT, ts REAL)")
        self._con.execute("CREATE INDEX IF NOT EXISTS hits_client_ts ON hits (client, ts)")
        self._con.commit()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ feed
    def save_feed(self, item: FeedItem) -> None:
        with self._lock:
            self._con.execute(
                "INSERT OR IGNORE INTO feed (item_id, received, item) VALUES (?, ?, ?)",
                (item.item_id, time.time(), item.model_dump_json()),
            )
            self._con.commit()

    def feed_items(self) -> list[FeedItem]:
        with self._lock:
            rows = self._con.execute("SELECT item FROM feed ORDER BY seq").fetchall()
        return [FeedItem.model_validate(json.loads(r[0])) for r in rows]

    # ------------------------------------------------------------------ rate limit
    def hit(self, client: str, limit: int, window_s: float = 60.0) -> bool:
        """Record a request; False if the client already made `limit` requests in the window."""
        now = time.time()
        with self._lock:
            self._con.execute("DELETE FROM hits WHERE ts < ?", (now - window_s,))
            (n,) = self._con.execute(
                "SELECT COUNT(*) FROM hits WHERE client = ? AND ts >= ?", (client, now - window_s)
            ).fetchone()
            if n >= limit:
                self._con.commit()
                return False
            self._con.execute("INSERT INTO hits (client, ts) VALUES (?, ?)", (client, now))
            self._con.commit()
            return True

    def clear(self) -> None:
        with self._lock:
            self._con.execute("DELETE FROM feed")
            self._con.execute("DELETE FROM hits")
            self._con.commit()
