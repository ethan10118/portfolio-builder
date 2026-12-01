"""Adapter contract tests with a mocked Yahoo module; no network required."""

import sys
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from engine.data import DataError, UnsupportedAssetError
from engine.providers.yahoo import YahooProvider


def fake_ticker(monkeypatch):
    ticker = Mock()
    ticker.history.return_value = pd.DataFrame(
        {"Close": [100.0]}, index=pd.to_datetime(["2024-01-31"])
    )
    ticker.get_history_metadata.return_value = {
        "symbol": "SPY", "currency": "USD", "instrumentType": "ETF",
        "exchangeName": "PCX", "longName": "Test fund",
    }
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=Mock(return_value=ticker)))
    return ticker


def test_adapter_requests_adjusted_prices(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    history = YahooProvider().fetch("SPY", date(2024, 1, 31), date(2024, 2, 1))
    assert history.info.symbol == "SPY"
    assert history.info.exchange == "NYSE_ARCA"
    assert history.info.currency == "USD"
    assert history.prices.iloc[0] == 100
    kwargs = ticker.history.call_args.kwargs
    assert kwargs["auto_adjust"] is True
    assert kwargs["actions"] is False
    assert kwargs["start"] == "2024-01-31"
    assert kwargs["end"] == "2024-02-01"


def test_provider_wrong_symbol_rejected(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    ticker.get_history_metadata.return_value["symbol"] = "QQQ"
    with pytest.raises(DataError, match="confirm"):
        YahooProvider().fetch("SPY", date(2024, 1, 31), date(2024, 2, 1))


def test_provider_failure_reported(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    ticker.history.side_effect = RuntimeError("mock network failure")
    with pytest.raises(DataError, match="retrieval failed"):
        YahooProvider().fetch("SPY", date(2024, 1, 31), date(2024, 2, 1))


def test_search_filters_unknown_venues_and_duplicates(monkeypatch):
    search = Mock(return_value=SimpleNamespace(quotes=[
        {"symbol": "AAPL", "quoteType": "EQUITY", "exchange": "NMS", "longname": "Apple"},
        {"symbol": "AAPL", "quoteType": "EQUITY", "exchange": "NMS", "longname": "Apple"},
        {"symbol": "ABC.L", "quoteType": "EQUITY", "exchange": "LSE", "longname": "Other"},
        {"symbol": "^GSPC", "quoteType": "INDEX", "exchange": "SNP"},
        {"symbol": "LEV", "quoteType": "ETF", "exchange": "PCX", "longname": "Example Daily 3x ETF"},
    ]))
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Search=search))
    result = YahooProvider().search("aapl")
    assert [r["symbol"] for r in result] == ["AAPL"]
    assert result[0]["exchange"] == "NASDAQ"
    assert search.call_args.kwargs["news_count"] == 0


def test_profile_keeps_partial_holdings_and_unknown_sector_basis(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    ticker.get_info.return_value = {
        "symbol": "SPY", "quoteType": "ETF", "exchange": "PCX", "currency": "USD",
        "longName": "Example fund",
    }
    ticker.get_funds_data.return_value = SimpleNamespace(
        asset_classes={"stockPosition": .99, "bondPosition": 0},
        sector_weightings={"technology": .30},
        top_holdings=pd.DataFrame({"Name": ["Example A"], "Holding Percent": [.07]}, index=["AAA"]),
    )
    result = YahooProvider().profile("SPY")
    assert result["equity_fraction"] == .99
    assert result["asset_class"] == "equity"
    assert result["holdings"][0]["weight"] == .07
    assert result["sector_basis"] == "unknown"
    assert result["sector_weights"] == {}
    assert result["as_of"] is None
    assert len(result["warnings"]) >= 2


def test_verified_bond_identity_has_no_invented_duration(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    ticker.get_info.return_value = {
        "symbol": "TIP", "quoteType": "ETF", "exchange": "PCX", "currency": "USD",
        "longName": "iShares TIPS Bond ETF",
    }
    ticker.get_funds_data.side_effect = RuntimeError("unavailable")
    result = YahooProvider().profile("TIP")
    assert result["asset_class"] == "tips"
    assert "duration" not in result
    assert result["holdings"] == []
    assert "ishares.com" in result["classification_source"]


def test_malformed_holding_total_is_not_normalized(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    ticker.get_info.return_value = {"symbol": "SPY", "quoteType": "ETF", "longName": "Fund"}
    ticker.get_funds_data.return_value = SimpleNamespace(
        asset_classes={"stockPosition": 1},
        top_holdings=pd.DataFrame({"Name": ["A", "B"], "Holding Percent": [.7, .6]}, index=["AAA", "BBB"]),
    )
    result = YahooProvider().profile("SPY")
    assert result["holdings"] == []
    assert any("rejected" in warning for warning in result["warnings"])


def test_confirmed_leverage_is_a_fatal_eligibility_error(monkeypatch):
    ticker = fake_ticker(monkeypatch)
    ticker.get_info.return_value = {
        "symbol": "SPY", "quoteType": "ETF", "longName": "Example Daily 3x ETF",
    }
    with pytest.raises(UnsupportedAssetError):
        YahooProvider().profile("SPY")