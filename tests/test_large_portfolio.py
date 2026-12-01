"""A full-size controlled portfolio: calculation checks independent of Yahoo."""

from copy import deepcopy
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from defaults import DEFAULT_CONFIG
from engine.data import AssetHistory, AssetInfo, month_end_sessions
from engine.service import AnalysisService


LARGE_SYMBOLS = ['AAPL', 'MSFT', 'NVDA', 'AVGO', 'ORCL', 'AMD', 'JPM', 'BAC', 'GS', 'MS', 'BLK', 'JNJ', 'UNH', 'ABBV', 'MRK', 'LLY', 'AMZN', 'HD', 'MCD', 'NKE', 'PG', 'KO', 'PEP', 'WMT', 'COST', 'CAT', 'GE', 'HON', 'UNP', 'XOM', 'CVX', 'GOOGL', 'META', 'IEF', 'TIP']


class LargeFixture:
    def __init__(self):
        self.dates = month_end_sessions(120, "2026-10")
        self.symbols = list(LARGE_SYMBOLS)
        # Different known return series ensure order/weight errors are visible.
        months = np.arange(120, dtype=float)[:, None]
        columns = np.arange(35, dtype=float)[None, :]
        self.returns = .003 + .018 * np.sin(months / 4 + columns / 7) + columns * .0001
        self.prices = 100 * np.vstack([np.ones(35), np.cumprod(1 + self.returns, axis=0)])

    def fetch(self, symbol, start, end):
        column = self.symbols.index(symbol)
        return AssetHistory(
            AssetInfo(symbol, f"Controlled fixture {symbol}", "USD", "EQUITY", "NASDAQ",
                      "Synthetic test fixture", datetime(2026, 11, 1, tzinfo=timezone.utc), synthetic=True),
            pd.Series(self.prices[:, column], index=self.dates),
        )

    def profile(self, symbol):
        return {"symbol": symbol, "name": f"Controlled fixture {symbol}",
                "instrument_type": "EQUITY", "asset_class": "equity",
                "sector": "Controlled test sector", "equity_fraction": 1,
                "holdings": [], "warnings": []}


def test_35_asset_result_has_exact_selected_universe_and_independent_monthly_accounting():
    source = LargeFixture()
    config = deepcopy(DEFAULT_CONFIG)
    config["positions"] = [{"symbol": symbol, "weight": 1 / len(LARGE_SYMBOLS)} for symbol in LARGE_SYMBOLS]
    config.update(data_mode="csv", end_month="2026-10", paths=200, risk_free_rate=.03)
    result = AnalysisService(lambda mode: source).analyze(config)
    weights = np.array([position["weight"] for position in config["positions"]])
    expected_monthly = source.returns @ weights
    growth = np.prod(1 + expected_monthly)
    assert result["history"]["monthly_returns"] == pytest.approx(expected_monthly)
    assert result["history"]["metrics"]["cumulative_return"] == pytest.approx(growth - 1)
    assert result["history"]["metrics"]["cagr"] == pytest.approx(growth ** .1 - 1)
    wealth = float(config["initial_capital"])
    for monthly in expected_monthly:
        wealth = wealth * (1 + monthly) + config["contribution_amount"]
    assert result["history"]["ending_wealth"] == pytest.approx(wealth)
    assert set(result["history"]["asset_metrics"]) == set(source.symbols)
    assert result["history"]["correlation"]["symbols"] == source.symbols
    assert np.shape(result["history"]["correlation"]["matrix"]) == (35, 35)
    assert len(result["projection"]["quantiles"]["p50"]) == 121
    for column, symbol in enumerate(source.symbols):
        expected = np.prod(1 + source.returns[:, column]) - 1
        assert result["history"]["asset_metrics"][symbol]["cumulative_return"] == pytest.approx(expected)
    monthly_rf = (1.03 ** (1 / 12)) - 1
    excess = expected_monthly - monthly_rf
    expected_sharpe = excess.mean() / excess.std(ddof=1) * np.sqrt(12)
    assert result["history"]["metrics"]["sharpe_ratio"] == pytest.approx(expected_sharpe)

