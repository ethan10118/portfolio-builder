"""FRED transport, units, and date validation; every HTTP response is mocked."""

import json
import traceback
from unittest.mock import Mock

import pytest
import requests

from engine.cache import SQLiteCache
from engine.data import DataError
from engine.providers.fred import API_URL, CSV_URL, FredProvider


def response(text, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = text.encode("utf-8")
    result.encoding = "utf-8"
    return result


def csv_response(rows="2024-01-02,4.00\n2024-01-03,4.10\n", series="DGS3MO", date_column="observation_date"):
    return response(f"{date_column},{series}\n{rows}")


def test_keyless_public_download_honors_range_and_preserves_raw_percent(monkeypatch):
    get = Mock(return_value=csv_response("2024-01-01,.\n2024-01-02,4.00\n2024-01-03,\n2024-01-04,0.00\n"))
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    result = FredProvider(api_key="").series("DGS3MO", "2024-01-01", "2024-01-04")
    assert result["observations"] == [{"date": "2024-01-02", "value": 4.0}, {"date": "2024-01-04", "value": 0.0}]
    assert result["missing_dates"] == ["2024-01-01", "2024-01-03"]
    assert result["latest"] == {"date": "2024-01-04", "value": 0.0}
    assert result["units"] == "Percent per year"
    assert result["yield_type"] == "nominal"
    assert result["tenor_months"] == 3
    assert result["transport"] == "public_csv"
    assert result["as_of"] == "2024-01-04"
    assert result["requested_start"] == "2024-01-01"
    assert result["requested_end"] == "2024-01-04"
    assert result["source_url"] == "https://fred.stlouisfed.org/series/DGS3MO"
    assert "not effective annual" in result["note"]
    get.assert_called_once_with(CSV_URL, params={"id": "DGS3MO", "cosd": "2024-01-01", "coed": "2024-01-04"}, timeout=(5, 15))


def test_api_key_keeps_documented_json_endpoint_and_schema(monkeypatch):
    get = Mock(return_value=response(json.dumps({"count": 3, "observations": [
        {"date": "2024-01-01", "value": "."},
        {"date": "2024-01-02", "value": "4.00"},
        {"date": "2024-01-03", "value": "4.10"},
    ]})))
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    result = FredProvider(api_key="private-key").series("DGS3MO", "2024-01-01", "2024-01-03")
    assert result["transport"] == "api_json"
    assert result["latest"]["value"] == 4.1
    assert result["missing_dates"] == ["2024-01-01"]
    assert get.call_args.args == (API_URL,)
    assert get.call_args.kwargs["params"]["api_key"] == "private-key"
    assert get.call_args.kwargs["params"]["units"] == "lin"
    assert "frequency" not in get.call_args.kwargs["params"]
    assert "private-key" not in json.dumps(result)


def test_negative_real_yields_are_valid_and_separately_labeled(monkeypatch):
    monkeypatch.setattr("engine.providers.fred.requests.get", Mock(return_value=csv_response(
        "2024-01-02,-0.25\n", series="DFII10", date_column="DATE",
    )))
    result = FredProvider(api_key="").series("DFII10", "2024-01-01", "2024-01-03")
    assert result["yield_type"] == "real"
    assert result["tenor_months"] == 120
    assert result["latest"]["value"] == -.25


@pytest.mark.parametrize("rows", [
    "2024-01-02,NaN\n", "2024-01-02,inf\n", "2024-01-02,-inf\n",
    "2024-01-02,4.00\n2024-01-02,4.01\n",  # duplicate
    "2024-01-03,4.00\n2024-01-02,4.01\n",  # descending
    "2023-12-31,4.00\n", "2024-01-04,4.00\n",  # outside requested range
    "2024-02-30,4.00\n", "2024-1-2,4.00\n",  # malformed dates
    "2024-01-02,.\n", "2024-01-02,4.00,unexpected\n", "",  # empty/malformed
])
def test_malformed_public_observations_are_rejected_not_repaired(monkeypatch, rows):
    get = Mock(return_value=csv_response(rows))
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    with pytest.raises(DataError, match="invalid data"):
        FredProvider(api_key="").series("DGS3MO", "2024-01-01", "2024-01-03")
    get.assert_called_once()


@pytest.mark.parametrize("body", [
    "observation_date,DGS10\n2024-01-02,4.00\n",
    "observation_date,DGS3MO,other\n2024-01-02,4.00,2.00\n",
    "<html>Service unavailable</html>",
])
def test_wrong_public_series_or_html_never_becomes_yield_data(monkeypatch, body):
    monkeypatch.setattr("engine.providers.fred.requests.get", Mock(return_value=response(body)))
    with pytest.raises(DataError):
        FredProvider(api_key="").series("DGS3MO", "2024-01-01", "2024-01-03")


def test_truncated_api_response_is_rejected(monkeypatch):
    payload = {"count": 2, "observations": [{"date": "2024-01-02", "value": "4.00"}]}
    monkeypatch.setattr("engine.providers.fred.requests.get", Mock(return_value=response(json.dumps(payload))))
    with pytest.raises(DataError):
        FredProvider(api_key="private-key").series("DGS3MO", "2024-01-01", "2024-01-03")


@pytest.mark.parametrize("start,end", [
    ("20240101", "2024-01-03"), ("2024-01-04", "2024-01-03"),
    ("2024-01-01", "2999-01-01"), ("1899-12-31", "1900-01-02"),
    ("1990-01-01", "2024-01-03"), (123, "2024-01-03"),
    ("", "2024-01-03"), ("2024-01-01", "2024-02-30"),
])
def test_invalid_requested_dates_fail_before_network(monkeypatch, start, end):
    get = Mock()
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    with pytest.raises(DataError):
        FredProvider(api_key="").series("DGS3MO", start, end)
    get.assert_not_called()


def test_api_error_and_traceback_never_reveal_key_or_trigger_public_retry(monkeypatch):
    get = Mock(side_effect=requests.HTTPError("request failed?api_key=private-key"))
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    provider = FredProvider(api_key="private-key")
    try:
        provider.series("DGS3MO", "2024-01-01", "2024-01-03")
    except DataError:
        rendered = traceback.format_exc()
    else:
        pytest.fail("Expected an unavailable-series error")
    assert "private-key" not in rendered
    get.assert_called_once()


def test_public_service_denial_is_not_bypassed_or_retried(monkeypatch):
    get = Mock(return_value=response("Forbidden", status=403))
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    with pytest.raises(DataError, match="public CSV service"):
        FredProvider(api_key="").series("DGS3MO", "2024-01-01", "2024-01-03")
    get.assert_called_once()


def test_cache_preserves_provenance_and_does_not_fall_back_when_expired(tmp_path, monkeypatch):
    now = [100.0]
    cache = SQLiteCache(tmp_path / "cache.sqlite3", clock=lambda: now[0])
    get = Mock(return_value=csv_response())
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    provider = FredProvider(api_key="", cache=cache)
    first = provider.series("DGS3MO", "2024-01-01", "2024-01-03")
    assert provider.series("DGS3MO", "2024-01-01", "2024-01-03") == first
    get.assert_called_once()
    now[0] += 86400
    get.side_effect = requests.ConnectionError("offline")
    with pytest.raises(DataError):
        provider.series("DGS3MO", "2024-01-01", "2024-01-03")
    assert get.call_count == 2


def test_cache_separates_requested_date_windows(tmp_path, monkeypatch):
    get = Mock(return_value=csv_response())
    monkeypatch.setattr("engine.providers.fred.requests.get", get)
    provider = FredProvider(api_key="", cache=SQLiteCache(tmp_path / "cache.sqlite3"))
    provider.series("DGS3MO", "2024-01-01", "2024-01-03")
    provider.series("DGS3MO", "2024-01-02", "2024-01-03")
    assert get.call_count == 2
