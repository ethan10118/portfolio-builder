"""Small SQLite cache. Expired observations are never a silent fallback."""

from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime
import json
import math
from pathlib import Path
import sqlite3
import threading
import time

import pandas as pd

from engine.data import AssetHistory, AssetInfo, DataError, normalize_symbols


class SQLiteCache:
    """Store JSON snapshots with an explicit expiry, preserving source timestamps.

    Connections are short lived so separate Flask requests can share the file.
    This class does not store credentials and uses no pickle deserialization.
    """

    def __init__(self, database_path: str | Path, clock=time.time, *,
                 max_entries=1000, max_bytes=64 * 1024 * 1024,
                 max_entry_bytes=2 * 1024 * 1024):
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("Use a temporary file for the shared SQLite cache.")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        for value in (max_entries, max_bytes, max_entry_bytes):
            if type(value) is not int or value <= 0:
                raise ValueError("Cache limits must be positive integers.")
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.max_entry_bytes = min(max_entry_bytes, max_bytes)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS market_cache ("
                "cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                "created_at REAL NOT NULL, expires_at REAL NOT NULL, "
                "payload_bytes INTEGER NOT NULL DEFAULT 0)"
            )
            # Migrate existing local databases without invalidating portfolios
            # or changing any fresh cached market observations.
            columns = {row[1] for row in connection.execute("PRAGMA table_info(market_cache)")}
            if "payload_bytes" not in columns:
                connection.execute("ALTER TABLE market_cache ADD COLUMN payload_bytes INTEGER NOT NULL DEFAULT 0")
            connection.execute(
                "UPDATE market_cache SET payload_bytes = length(CAST(payload AS BLOB)) "
                "WHERE payload_bytes = 0"
            )
            connection.execute("CREATE INDEX IF NOT EXISTS cache_expiry ON market_cache(expires_at)")
            self._prune(connection, self.clock())

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=15)
        try:
            with connection:
                yield connection
        finally:
            # sqlite3's connection context commits/rolls back but does not close.
            connection.close()

    def _prune(self, connection, now):
        """Bound stored payloads; SQLite can retain reusable pages after deletion."""
        connection.execute("DELETE FROM market_cache WHERE expires_at <= ?", (now,))
        connection.execute("DELETE FROM market_cache WHERE payload_bytes > ?", (self.max_entry_bytes,))
        rows = connection.execute(
            "SELECT cache_key, payload_bytes FROM market_cache ORDER BY created_at, rowid"
        ).fetchall()
        count, size = len(rows), sum(row[1] for row in rows)
        remove = []
        for key, payload_bytes in rows:
            if count <= self.max_entries and size <= self.max_bytes:
                break
            remove.append((key,))
            count -= 1
            size -= payload_bytes
        connection.executemany("DELETE FROM market_cache WHERE cache_key = ?", remove)

    def get(self, key: str):
        """Return a fresh snapshot or None. No request silently uses stale data."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload, expires_at FROM market_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            now = self.clock()
            if row is not None and row[1] <= now:
                # The expiry predicate protects a concurrent fresh replacement.
                connection.execute(
                    "DELETE FROM market_cache WHERE cache_key = ? AND expires_at <= ?", (key, now)
                )
                return None
        if row is None:
            return None
        try:
            return json.loads(row[0])
        except (TypeError, ValueError):
            return None

    def set(self, key: str, payload, ttl_seconds: float = 86400):
        if isinstance(ttl_seconds, bool) or not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("Cache lifetime must be positive.")
        encoded = json.dumps(payload, allow_nan=False, separators=(",", ":"))
        size = len(encoded.encode("utf-8"))
        if not isinstance(key, str) or len(key.encode("utf-8")) > 1024:
            raise ValueError("Cache keys must be text of at most 1024 bytes.")
        now = self.clock()
        with self._connect() as connection:
            # Serialize the insert and quota enforcement across connections.
            connection.execute("BEGIN IMMEDIATE")
            if size <= self.max_entry_bytes:
                connection.execute(
                    "INSERT INTO market_cache (cache_key, payload, created_at, expires_at, payload_bytes) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT(cache_key) DO UPDATE SET "
                    "payload = excluded.payload, created_at = excluded.created_at, "
                    "expires_at = excluded.expires_at, payload_bytes = excluded.payload_bytes",
                    (key, encoded, now, now + ttl_seconds, size),
                )
            else:
                # Oversized responses still serve the current calculation;
                # retaining them would defeat the bounded cache contract.
                connection.execute("DELETE FROM market_cache WHERE cache_key = ?", (key,))
            self._prune(connection, now)
        return size <= self.max_entry_bytes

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
        requested = getattr(provider, "parallel_requests", 1)
        self.parallel_requests = min(requested, 3) if type(requested) is int and requested > 0 else 1
        # A fixed array avoids an ever-growing lock for every search query.
        # Colliding keys only serialize; they cannot return each other's data.
        self._locks = tuple(threading.Lock() for _ in range(64))

    def _key(self, kind, *parts):
        return json.dumps(["portfolio-builder-v1", self.namespace, kind, *parts])

    def _snapshot(self, key, load, ttl):
        snapshot = self.cache.get(key)
        if snapshot is not None:
            return snapshot
        with self._locks[hash(key) % len(self._locks)]:
            snapshot = self.cache.get(key)
            if snapshot is None:
                snapshot = load()
                self.cache.set(key, snapshot, ttl)
            return snapshot

    def fetch(self, symbol: str, start: date, end: date) -> AssetHistory:
        symbol = normalize_symbols([symbol])[0]
        key = self._key("prices", symbol, start.isoformat(), end.isoformat())
        def load():
            history = self.provider.fetch(symbol, start, end)
            info = asdict(history.info)
            info["retrieved_at"] = history.info.retrieved_at.isoformat()
            # Nulls are retained as missing prices, then rejected by monthly
            # validation if required. Infinity cannot be persisted as JSON.
            prices = [None if pd.isna(v) else float(v) for v in history.prices]
            if any(v is not None and not math.isfinite(v) for v in prices):
                raise DataError(f"{symbol}: nonfinite provider prices cannot be cached.")
            return {
                "info": info,
                # Daily data retain exchange-local dates across DST changes.
                # Parsing mixed UTC offsets back into one date index is unsafe.
                "dates": [d.tz_localize(None).normalize().isoformat() for d in history.prices.index],
                "prices": prices,
            }
        snapshot = self._snapshot(key, load, self.history_ttl)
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
        return self._snapshot(key, lambda: self.provider.profile(symbol), self.profile_ttl)

    def search(self, query: str) -> list[dict]:
        if not isinstance(query, str) or len(query) > 80:
            raise DataError("Search must be text of at most 80 characters.")
        query = query.strip()
        key = self._key("search", query.casefold())
        return self._snapshot(key, lambda: self.provider.search(query), self.search_ttl)
