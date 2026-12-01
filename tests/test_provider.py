"""CSV, demo, and FRED contracts with no dependency on live servers."""

from datetime import date
import json
from unittest.mock import Mock

import numpy as np
import pytest
import requests

from engine.data import DataError, load_monthly_data
from engine.providers.csv import CSVProvider
from engine.providers.demo import DemoProvider, DEMO_END_MONTH
from engine.providers.fred import FredProvider


def make_csv(tmp_path, prices=None, **changes):
    meta = {
        "symbol": "AAA", "name": "Example", "currency": "USD",
        "instrument_type": "EQUITY", "exchange": "NYSE", "source": "Synthetic test",
        "retrieved_at": "2024-04-01T12:00:00+00:00", "adjustment": "total_return_adjusted",
    }
    meta.update(changes)
    (tmp_path / "assets.json").write_text(json.dumps({"schema_version": 1, "assets": {"AAA": meta}}))
    (tmp_path / "AAA.csv").write_text(prices or "date,adjusted_close\n2024-01-31,100\n2024-02-29,110\n2024-03-28,99\n")
    return tmp_path


def test_csv_adjustment_metadata_and_returns(tmp_path):
    provider = CSVProvider(make_csv(tmp_path))
    result = load_monthly_data(["AAA"], 2, provider, "2024-03")
    np.testing.assert_allclose(result.returns["AAA"], [.1, -.1])
    assert result.assets["AAA"].retrieved_at.isoformat() == "2024-04-01T12:00:00+00:00"
    assert provider.search("example")[0]["symbol"] == "AAA"
    profile = provider.profile("AAA")
    assert profile["as_of"] is None
    assert profile["sector_basis"] == "unknown"


@pytest.mark.parametrize("changes", [
    {"adjustment": "raw_close"}, {"currency": "EUR"},
    {"instrument_type": "INDEX"}, {"exchange": "LSE"},
    {"retrieved_at": "2024-04-01T12:00:00"}, {"symbol": "BBB"},
])
def test_csv_rejects_unsupported_or_ambiguous_metadata(tmp_path, changes):
    with pytest.raises(DataError):
        CSVProvider(make_csv(tmp_path, **changes))


@pytest.mark.parametrize("rows", [
    "2024-01-31,100\n2024-01-31,101\n",
    "not-a-date,100\n", "2024-02-30,100\n", "2024-1-31,100\n",
    "2024-01-31,NaN\n", "2024-01-31,inf\n", "2024-01-31,-1\n",
])
def test_csv_rejects_invalid_rows(tmp_path, rows):
    provider = CSVProvider(make_csv(tmp_path, "date,adjusted_close\n" + rows))
    with pytest.raises(DataError):
        provider.fetch("AAA", date(2024, 1, 1), date(2024, 4, 1))


def test_csv_path_traversal_and_missing_endpoint(tmp_path):
    provider = CSVProvider(make_csv(tmp_path, "date,adjusted_close\n2024-01-31,100\n2024-02-29,110\n2024-03-27,99\n"))
    with pytest.raises(DataError):
        provider.fetch("../AAA", date(2024, 1, 1), date(2024, 4, 1))
    with pytest.raises(DataError, match="2024-03-28"):
        load_monthly_data(["AAA"], 2, provider, "2024-03")


def test_demo_is_complete_and_explicitly_synthetic():
    provider = DemoProvider()
    symbols = [r["symbol"] for r in provider.search("")]
    result = load_monthly_data(symbols, 180, provider, DEMO_END_MONTH)
    assert result.prices.shape == (181, 9)
    assert result.returns.shape == (180, 9)
    assert np.isfinite(result.returns.to_numpy()).all()
    assert all("Synthetic" in asset.source for asset in result.assets.values())
    for symbol in symbols:
        profile = provider.profile(symbol)
        assert "Synthetic" in profile["name"]
        assert all("not market" in warning.lower() for warning in profile["warnings"])
        assert sum(h["weight"] for h in profile["holdings"]) <= 1
    assert provider.profile("IEF")["asset_class"] == "nominal_treasury"
    assert provider.profile("TIP")["asset_class"] == "tips"


def test_fred_missing_key_uses_public_csv_without_exposing_credentials(monkeypatch):
    response = Mock()
    response.text = "observation_date,DGS10\n2024-01-02,4.00\n2024-01-03,4.10\n"
    request = Mock(return_value=response)
    monkeypatch.setattr("engine.providers.fred.requests.get", request)
    provider = FredProvider(api_key="")
    result = provider.series("DGS10", "2024-01-01", "2024-01-03")
    assert result["latest"] == {"date": "2024-01-03", "value": 4.10}
    assert "fredgraph.csv" in request.call_args.args[0]
    assert "api_key" not in request.call_args.kwargs.get("params", {})


def test_fred_returns_yield_context_not_returns(monkeypatch):
    response = Mock()
    response.json.return_value = {"observations": [
        {"date": "2024-01-01", "value": "."},
        {"date": "2024-01-02", "value": "4.00"},
        {"date": "2024-01-03", "value": "4.10"},
    ]}
    request = Mock(return_value=response)
    monkeypatch.setattr("engine.providers.fred.requests.get", request)
    result = FredProvider(api_key="private-key").series("DGS10", "2024-01-01", "2024-01-03")
    assert result["observations"] == [{"date": "2024-01-02", "value": 4.0}, {"date": "2024-01-03", "value": 4.1}]
    assert result["units"] == "Percent per year"
    assert result["as_of"] == "2024-01-03"
    assert result["latest"]["value"] == 4.1
    assert "not a point-in-time" in result["note"]
    assert request.call_args.kwargs["timeout"] == (5, 15)


def test_fred_error_does_not_expose_key(monkeypatch):
    monkeypatch.setattr("engine.providers.fred.requests.get", Mock(side_effect=requests.HTTPError("api_key=private-key")))
    with pytest.raises(DataError) as error:
        FredProvider(api_key="private-key").series("DGS10")
    assert "private-key" not in str(error.value)


def test_fred_disallows_unapproved_series():
    with pytest.raises(DataError, match="Unsupported"):
        FredProvider(api_key="private-key").series("DTB3")
