"""Cache expiry and round trips cannot change data semantics."""

from datetime import date, datetime, timezone
from unittest.mock import Mock

import pandas as pd
import pytest

from engine.cache import CachedProvider, SQLiteCache
from engine.data import AssetHistory, AssetInfo, DataError, load_monthly_data


def test_expired_cache_is_unavailable(tmp_path):
    now = [100.0]
    cache = SQLiteCache(tmp_path / "cache.db", clock=lambda: now[0])
    cache.set("key", {"a": 1}, ttl_seconds=10)
    assert cache.get("key") == {"a": 1}
    now[0] = 110.0
    assert cache.get("key") is None


def test_parameterized_keys_and_independent_snapshots(tmp_path):
    cache = SQLiteCache(tmp_path / "cache.db")
    key = "'; DROP TABLE market_cache; --"
    cache.set(key, {"numbers": [1, 2]})
    result = cache.get(key)
    result["numbers"].append(3)
    assert cache.get(key) == {"numbers": [1, 2]}
    cache.set("another", [])
    assert cache.get("another") == []


def test_provider_cache_preserves_local_dates_across_dst(tmp_path):
    dates = pd.DatetimeIndex(["2024-01-31", "2024-02-29", "2024-03-28"], tz="America/New_York")
    info = AssetInfo("AAA", "Test", "USD", "ETF", "NYSE_ARCA", "Fixture", datetime(2024, 4, 1, tzinfo=timezone.utc))
    provider = Mock()
    provider.fetch.return_value = AssetHistory(info, pd.Series([100, 110, 99], index=dates))
    wrapped = CachedProvider(provider, SQLiteCache(tmp_path / "cache.db"))
    first = load_monthly_data(["AAA"], 2, wrapped, "2024-03")
    second = load_monthly_data(["AAA"], 2, wrapped, "2024-03")
    pd.testing.assert_frame_equal(first.prices, second.prices)
    assert second.assets["AAA"].retrieved_at == info.retrieved_at
    assert second.prices.index[-1] == pd.Timestamp("2024-03-28")
    provider.fetch.assert_called_once()


def test_expired_provider_data_not_used_when_network_fails(tmp_path):
    now = [100.0]
    cache = SQLiteCache(tmp_path / "cache.db", clock=lambda: now[0])
    provider = Mock()
    provider.profile.return_value = {"symbol": "AAA", "retrieved_at": "old snapshot"}
    wrapped = CachedProvider(provider, cache, profile_ttl=1)
    assert wrapped.profile("AAA")["symbol"] == "AAA"
    now[0] = 102.0
    provider.profile.side_effect = DataError("network failed")
    with pytest.raises(DataError, match="network failed"):
        wrapped.profile("AAA")


def test_cache_keeps_date_ranges_separate(tmp_path):
    cache = SQLiteCache(tmp_path / "cache.db")
    provider = Mock()
    provider.fetch.return_value = AssetHistory(
        AssetInfo("AAA", "Test", "USD", "ETF", "NYSE_ARCA", "Fixture", datetime.now(timezone.utc)),
        pd.Series([100], index=pd.to_datetime(["2024-01-31"])),
    )
    wrapped = CachedProvider(provider, cache)
    wrapped.fetch("AAA", date(2024, 1, 1), date(2024, 2, 1))
    wrapped.fetch("AAA", date(2023, 1, 1), date(2024, 2, 1))
    assert provider.fetch.call_count == 2