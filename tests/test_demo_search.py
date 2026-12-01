"""Name lookup suggests only available fixtures and preserves data-source boundaries."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from engine.data import DataError
from engine.providers.csv import CSVProvider
from engine.providers.demo import DemoProvider
from engine.providers.yahoo import YahooProvider


@pytest.mark.parametrize("query,symbol", [
    ("Apple", "AAPL"),
    ("micro", "MSFT"),
    (" Alphabet ", "GOOGL"),
    ("google", "GOOGL"),
    ("JP Morgan", "JPM"),
    ("j.p. morgan", "JPM"),
    ("Vanguard Total Stock", "VTI"),
    ("Vanguard Total International", "VXUS"),
    ("7-10 Year Treasury", "IEF"),
    ("inflation protected", "TIP"),
    ("S&P 500", "SPY"),
])
def test_demo_company_and_fund_names_resolve_to_available_tickers(query, symbol):
    results = DemoProvider().search(query)
    assert [result["symbol"] for result in results] == [symbol]
    assert results[0]["name"].startswith("Synthetic demo: ")
    assert set(results[0]) == {"symbol", "name", "instrument_type", "exchange", "currency"}


def test_demo_keeps_ticker_and_fixture_description_lookup():
    provider = DemoProvider()
    assert provider.search(" aapl ")[0]["symbol"] == "AAPL"
    assert provider.search("Technology stock A")[0]["symbol"] == "AAPL"
    assert "Alphabet Class A" in provider.search("Google")[0]["name"]
    assert len(provider.search("")) == len(provider.assets)


def test_demo_does_not_invent_data_for_other_companies():
    provider = DemoProvider()
    assert provider.search("Nvidia") == []
    assert provider.search("NVDA") == []
    assert provider.search("!@#$") == []


@pytest.mark.parametrize("query", [None, 123, "a" * 81])
def test_demo_preserves_query_validation(query):
    with pytest.raises(DataError):
        DemoProvider().search(query)


def test_alias_lookup_does_not_mutate_dataset_metadata_or_csv_search():
    demo = DemoProvider()
    original_name = demo.assets["AAPL"]["name"]
    assert "Apple" in demo.search("Apple")[0]["name"]
    assert demo.assets["AAPL"]["name"] == original_name
    assert demo.profile("AAPL")["name"] == original_name
    csv = CSVProvider(demo.directory)
    assert csv.search("Apple") == []
    assert csv.search("AAPL")[0]["name"] == original_name


def test_live_company_name_search_remains_provider_driven(monkeypatch):
    search = Mock(return_value=SimpleNamespace(quotes=[{
        "symbol": "MSFT", "quoteType": "EQUITY", "exchange": "NMS",
        "longname": "Microsoft Corporation",
    }]))
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Search=search))
    results = YahooProvider().search("Microsoft")
    assert search.call_args.args == ("Microsoft",)
    assert results[0]["symbol"] == "MSFT"
    assert results[0]["name"] == "Microsoft Corporation"
    assert "Synthetic" not in results[0]["name"]
