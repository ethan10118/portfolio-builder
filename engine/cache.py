"""Small SQLite cache. Expired observations are never a silent fallback."""

from dataclasses import asdict
from datetime import date, datetime
import json
import math
from pathlib import Path
import sqlite3
import time

import pandas as pd

from engine.data import AssetHistory, AssetInfo, DataError, normalize_symbols


class SQLiteCache:
    """Store JSON snapshots with an explicit expiry, preserving source timestamps.

    Connections are short lived so separate Flask requests can share the file.
    This class does not store credentials and uses no pickle deserialization.
    """

    def __init__(self, database_path: str | Path, clock=time.time):
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("Use a temporary file for the shared SQLite cache.")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS market_cache ("
                "cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                "created_at REAL NOT NULL, expires_at REAL NOT NULL)"
            )

    def _connect(self):
        return sqlite3.connect(self.path, timeout=15)

    def get(self, key: str):
        """Return a fresh snapshot or None. No request silently uses stale data."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload, expires_at FROM market_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if row is None or row[1] <= self.clock():
            return None
        try:
            return json.loads(row[0])
        except (TypeError, ValueError):
            return None

    def set(self, key: str, payload, ttl_seconds: float = 86400):
        if isinstance(ttl_seconds, bool) or not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("Cache lifetime must be positive.")
        encoded = json.dumps(payload, allow_nan=False, separators=(",", ":"))
        now = self.clock()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO market_cache (cache_key, payload, created_at, expires_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(cache_key) DO UPDATE SET "
                "payload = excluded.payload, created_at = excluded.created_at, "
                "expires_at = excluded.expires_at",
                (key, encoded, now, now + ttl_seconds),
            )

    def clear(self):
        with self._connect() as connection:
            connection.execute("DELETE FROM market_cache")


class CachedProvider:
    """Provider decorator: price/profile TTL 24h, search TTL 15 minutes."""

    def __init__(self, provider, cache: SQLiteCache, namespace="yahoo",
                 history_ttl=86400, profile_ttl=86400, search_ttl=900):
        self.provider = provider
        self.cache = cache
        self.namespace = namespace
        self.history_ttl = history_ttl
        self.profile_ttl = profile_ttl
        self.search_ttl = search_ttl

    def _key(self, kind, *parts):
        return json.dumps(["portfolio-builder-v1", self.namespace, kind, *parts])

    def fetch(self, symbol: str, start: date, end: date) -> AssetHistory:
        symbol = normalize_symbols([symbol])[0]
        key = self._key("prices", symbol, start.isoformat(), end.isoformat())
        snapshot = self.cache.get(key)
        if snapshot is None:
            history = self.provider.fetch(symbol, start, end)
            info = asdict(history.info)
            info["retrieved_at"] = history.info.retrieved_at.isoformat()
            # Nulls are retained as missing prices, then rejected by monthly
            # validation if required. Infinity cannot be persisted as JSON.
            prices = [None if pd.isna(v) else float(v) for v in history.prices]
            if any(v is not None and not math.isfinite(v) for v in prices):
                raise DataError(f"{symbol}: nonfinite provider prices cannot be cached.")
            snapshot = {
                "info": info,
                # Daily data retain exchange-local dates across DST changes.
                # Parsing mixed UTC offsets back into one date index is unsafe.
                "dates": [d.tz_localize(None).normalize().isoformat() for d in history.prices.index],
                "prices": prices,
            }
            self.cache.set(key, snapshot, self.history_ttl)
        info = dict(snapshot["info"])
        info["retrieved_at"] = datetime.fromisoformat(info["retrieved_at"])
        return AssetHistory(
            AssetInfo(**info),
            pd.Series(snapshot["prices"], index=pd.to_datetime(snapshot["dates"]),
                      name=symbol, dtype=float),
        )

    def profile(self, symbol: str) -> dict:
        symbol = normalize_symbols([symbol])[0]
        key = self._key("profile", symbol)
        snapshot = self.cache.get(key)
        if snapshot is None:
            snapshot = self.provider.profile(symbol)
            self.cache.set(key, snapshot, self.profile_ttl)
        return snapshot

    def search(self, query: str) -> list[dict]:
        if not isinstance(query, str) or len(query) > 80:
            raise DataError("Search must be text of at most 80 characters.")
        query = query.strip()
        key = self._key("search", query.casefold())
        snapshot = self.cache.get(key)
        if snapshot is None:
            snapshot = self.provider.search(query)
            self.cache.set(key, snapshot, self.search_ttl)
        return snapshot