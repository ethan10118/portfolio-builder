"""Offline concurrency, bounded-cache, and unchanged financial-result checks."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import json
import sqlite3
import threading

import pandas as pd
import pytest

from defaults import DEMO_CONFIG
from engine.cache import CachedProvider, SQLiteCache
from engine.data import AssetHistory, AssetInfo, DataError, UnsupportedAssetError, load_monthly_data, provider_map
from engine.providers.demo import DEMO_END_MONTH, DemoProvider
from engine.service import AnalysisService


def stored_rows(path):
    with sqlite3.connect(path) as connection:
        return connection.execute("SELECT cache_key, payload, payload_bytes FROM market_cache ORDER BY rowid").fetchall()


def test_cache_expires_rows_and_evicts_oldest_without_touching_portfolios(tmp_path):
    path = tmp_path / "shared.sqlite3"
    now = [100.0]
    cache = SQLiteCache(path, clock=lambda: now[0], max_entries=2)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE portfolios (id TEXT)")
        connection.execute("INSERT INTO portfolios VALUES ('saved-portfolio')")
    cache.set("first", {"value": 1}, ttl_seconds=1)
    now[0] = 102.0
    assert cache.get("first") is None
    assert stored_rows(path) == []
    cache.set("second", {"value": 2})
    cache.set("third", {"value": 3})
    cache.set("fourth", {"value": 4})
    assert cache.get("second") is None
    assert cache.get("third") == {"value": 3}
    assert cache.get("fourth") == {"value": 4}
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT id FROM portfolios").fetchone() == ("saved-portfolio",)


def test_byte_quota_and_oversized_payloads_are_not_retained(tmp_path):
    path = tmp_path / "cache.sqlite3"
    cache = SQLiteCache(path, max_bytes=50, max_entry_bytes=30)
    assert cache.set("a", "a" * 20)
    assert cache.set("b", "b" * 20)
    assert cache.set("c", "c" * 20)
    rows = stored_rows(path)
    assert sum(row[2] for row in rows) <= 50
    assert cache.get("a") is None
    assert cache.get("c") == "c" * 20
    assert not cache.set("c", "x" * 100)
    assert cache.get("c") is None
    # Escaped non-ASCII text is counted as its actual serialized storage size.
    assert cache.set("unicode", "ééé")
    for _, encoded, size in stored_rows(path):
        assert size == len(encoded.encode("utf-8"))


def test_existing_cache_schema_is_migrated_and_pruned(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE market_cache (cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, "
            "created_at REAL NOT NULL, expires_at REAL NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO market_cache VALUES (?, ?, ?, ?)",
            [("expired", "{}", 0, 1), ("fresh", '{"value":1}', 1, 200),
             ("too-large", json.dumps("x" * 100), 2, 200)],
        )
    cache = SQLiteCache(path, clock=lambda: 100, max_entry_bytes=30)
    assert cache.get("fresh") == {"value": 1}
    assert [row[0] for row in stored_rows(path)] == ["fresh"]


def test_concurrent_cache_writes_cannot_race_past_quotas(tmp_path):
    path = tmp_path / "concurrent.sqlite3"
    cache = SQLiteCache(path, max_entries=8, max_bytes=150)
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda n: cache.set(str(n), {"number": n}), range(80)))
    rows = stored_rows(path)
    assert len(rows) <= 8
    assert sum(row[2] for row in rows) <= 150


def test_overlapping_same_key_requests_share_one_source_fetch(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class Provider:
        calls = 0

        def profile(self, symbol):
            self.calls += 1
            entered.set()
            assert release.wait(timeout=5)
            return {"symbol": symbol, "source": "offline test"}

    source = Provider()
    wrapped = CachedProvider(source, SQLiteCache(tmp_path / "cache.sqlite3"))
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(wrapped.profile, "AAA") for _ in range(8)]
        try:
            assert entered.wait(timeout=5)
        finally:
            release.set()
        results = [future.result(timeout=5) for future in futures]
    assert source.calls == 1
    assert all(item == {"symbol": "AAA", "source": "offline test"} for item in results)
    results[0]["source"] = "caller mutation"
    assert wrapped.profile("AAA")["source"] == "offline test"


def test_source_exception_releases_key_lock_without_stale_fallback(tmp_path):
    class Provider:
        calls = 0

        def search(self, query):
            self.calls += 1
            if self.calls == 1:
                raise DataError("source unavailable")
            return [{"symbol": "AAA"}]

    source = Provider()
    wrapped = CachedProvider(source, SQLiteCache(tmp_path / "cache.sqlite3"))
    with pytest.raises(DataError, match="source unavailable"):
        wrapped.search("aaa")
    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(wrapped.search, "aaa").result(timeout=5) == [{"symbol": "AAA"}]
    assert source.calls == 2


def test_provider_parallelism_is_capped_and_results_keep_input_order():
    class Provider:
        parallel_requests = 99

    barrier = threading.Barrier(3)
    lock = threading.Lock()
    active = peak = 0

    def load(index):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            if index < 3:
                barrier.wait(timeout=5)
            return index * 10
        finally:
            with lock:
                active -= 1

    assert provider_map(Provider(), load, list(range(15))) == [i * 10 for i in range(15)]
    assert peak == 3
    assert active == 0


def test_custom_provider_without_opt_in_runs_in_calling_thread():
    caller = threading.get_ident()
    assert provider_map(object(), lambda _: threading.get_ident(), [1, 2, 3]) == [caller] * 3


def test_parallel_price_alignment_matches_sequential_and_still_rejects_gaps():
    class Provider:
        parallel_requests = 3
        missing = False

        def fetch(self, symbol, start, end):
            prices = [100, 110, 99]
            if self.missing and symbol == "BBB":
                prices[1] = float("nan")
            info = AssetInfo(symbol, symbol, "USD", "EQUITY", "NASDAQ", "Offline test",
                             datetime(2024, 4, 1, tzinfo=timezone.utc))
            return AssetHistory(info, pd.Series(prices, index=pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-28"])))

    source = Provider()
    symbols = ["CCC", "AAA", "BBB"]
    parallel = load_monthly_data(symbols, 2, source, "2024-03")
    source.parallel_requests = 1
    serial = load_monthly_data(symbols, 2, source, "2024-03")
    assert list(parallel.prices.columns) == symbols
    pd.testing.assert_frame_equal(parallel.prices, serial.prices)
    pd.testing.assert_frame_equal(parallel.returns, serial.returns)
    assert parallel.assets == serial.assets
    source.parallel_requests, source.missing = 3, True
    with pytest.raises(DataError, match="BBB: missing or invalid month-end"):
        load_monthly_data(symbols, 2, source, "2024-03")


def test_parallel_profiles_preserve_financial_results_and_optional_warning_order():
    class Provider(DemoProvider):
        parallel_requests = 3

        def profile(self, symbol):
            if symbol in {"VTI", "TIP"}:
                raise DataError("fixture metadata unavailable")
            return super().profile(symbol)

    config = deepcopy(DEMO_CONFIG)
    config.update(paths=200, horizon_years=1, risk_free_rate=0.03)
    provider = Provider()
    service = AnalysisService(lambda mode: provider, DEMO_END_MONTH)
    parallel = service.analyze(config)
    provider.parallel_requests = 1
    sequential = service.analyze(config)
    for key in ["history", "projection", "exposure", "rates", "warnings", "input_snapshot"]:
        assert parallel[key] == sequential[key]
    errors = [message for message in parallel["warnings"] if "metadata unavailable" in message]
    assert errors[0].startswith("VTI:") and errors[1].startswith("TIP:")


def test_parallel_profile_eligibility_error_is_fatal():
    class Provider(DemoProvider):
        parallel_requests = 3

        def profile(self, symbol):
            if symbol == "JPM":
                raise UnsupportedAssetError("confirmed unsupported asset")
            return super().profile(symbol)

    config = deepcopy(DEMO_CONFIG)
    config.update(paths=200, horizon_years=1)
    with pytest.raises(UnsupportedAssetError, match="confirmed unsupported"):
        AnalysisService(lambda mode: Provider(), DEMO_END_MONTH).analyze(config)
