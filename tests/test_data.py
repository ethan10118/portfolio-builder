"""Deterministic synthetic fixtures, not actual market observations."""

from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from engine.data import (
    AssetHistory, AssetInfo, DataError, load_monthly_data,
    month_end_sessions, normalize_symbols,
)


DATES = pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-28"])


class FixtureProvider:
    def __init__(self, prices=None, currency="USD", kind="ETF", exchange="NYSE_ARCA"):
        self.prices = prices if prices is not None else {
            "AAA": pd.Series([100., 110., 99.], index=DATES),
            "BBB": pd.Series([50., 50., 55.], index=DATES),
        }
        self.currency = currency
        self.kind = kind
        self.exchange = exchange
        self.calls = []

    def fetch(self, symbol, start, end):
        self.calls.append((symbol, start, end))
        return AssetHistory(
            AssetInfo(symbol, symbol, self.currency, self.kind,
                      self.exchange, "Test fixture", datetime.now(timezone.utc)),
            self.prices[symbol],
        )


def test_month_end_uses_exchange_calendar():
    # March 29 was Good Friday; March 28 was the last trading session.
    np.testing.assert_array_equal(month_end_sessions(2, "2024-03"), DATES)


def test_aligned_returns_and_provenance():
    provider = FixtureProvider()
    result = load_monthly_data([" aaa ", "BBB"], 2, provider, "2024-03")
    assert result.prices.shape == (3, 2)
    assert result.returns.shape == (2, 2)
    assert result.returns.columns.tolist() == ["AAA", "BBB"]
    assert result.as_of == pd.Timestamp("2024-03-28")
    assert result.assets["AAA"].source == "Test fixture"
    np.testing.assert_allclose(result.returns.to_numpy(), [[.10, 0], [-.10, .10]])
    assert provider.calls[0] == ("AAA", date(2024, 1, 31), date(2024, 3, 29))


def test_missing_endpoint_is_not_filled():
    earlier = pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-27"])
    provider = FixtureProvider({"AAA": pd.Series([100, 110, 99], index=earlier)})
    with pytest.raises(DataError, match="2024-03-28"):
        load_monthly_data(["AAA"], 2, provider, "2024-03")


@pytest.mark.parametrize("bad_price", [0, -1, np.nan, np.inf])
def test_invalid_prices(bad_price):
    provider = FixtureProvider({"AAA": pd.Series([100, bad_price, 99], index=DATES)})
    with pytest.raises(DataError, match="2024-02-29"):
        load_monthly_data(["AAA"], 2, provider, "2024-03")


@pytest.mark.parametrize("kwargs", [
    {"currency": "EUR"}, {"kind": "INDEX"}, {"exchange": "LSE"},
])
def test_unsupported_instruments(kwargs):
    with pytest.raises(DataError):
        load_monthly_data(["AAA"], 2, FixtureProvider(**kwargs), "2024-03")


def test_duplicate_price_dates():
    dates = pd.to_datetime(["2024-01-31", "2024-02-29", "2024-02-29", "2024-03-28"])
    provider = FixtureProvider({"AAA": pd.Series([100, 110, 110, 99], index=dates)})
    with pytest.raises(DataError, match="duplicate"):
        load_monthly_data(["AAA"], 2, provider, "2024-03")


@pytest.mark.parametrize("symbols", [[], ["AAA", "aaa"], ["^GSPC"], [""]])
def test_invalid_symbols(symbols):
    with pytest.raises(DataError):
        normalize_symbols(symbols)


def test_incomplete_month_rejected():
    current = pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m")
    with pytest.raises(DataError, match="complete"):
        month_end_sessions(2, current)