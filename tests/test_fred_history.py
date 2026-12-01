"""Rate-panel aggregation preserves dates, partial coverage, and yield type."""

from unittest.mock import Mock

import pytest

from engine.data import DataError
from engine.providers.fred import FredProvider, NOMINAL_SERIES, REAL_SERIES, SERIES


def observation(series_id, start=None, end=None):
    return {"series_id": series_id, **SERIES[series_id],
            "observations": [{"date": "2024-01-02", "value": 4.0}],
            "latest": {"date": "2024-01-02", "value": 4.0},
            "as_of": "2024-01-02", "requested_start": start, "requested_end": end}


def test_panel_collects_all_tenors_in_same_window_and_separates_real(monkeypatch):
    provider = FredProvider(api_key="")
    series = Mock(side_effect=observation)
    monkeypatch.setattr(provider, "series", series)
    result = provider.rate_history(years=15, end="2026-11-27")
    assert result["available"] is True
    assert result["complete"] is True
    assert result["requested_start"] == "2011-11-27"
    assert result["requested_end"] == "2026-11-27"
    assert result["nominal_series"] == list(NOMINAL_SERIES)
    assert result["real_series"] == list(REAL_SERIES)
    assert list(result["series"]) == [*NOMINAL_SERIES, *REAL_SERIES]
    assert "CPIAUCSL" not in result["series"]
    assert result["series"]["DGS3MO"]["tenor_months"] == 3
    assert result["series"]["DGS30"]["tenor_months"] == 360
    assert result["series"]["DFII10"]["yield_type"] == "real"
    assert all(call.args[1:] == ("2011-11-27", "2026-11-27") for call in series.call_args_list)


def test_leap_day_window_uses_calendar_anniversary(monkeypatch):
    provider = FredProvider(api_key="")
    monkeypatch.setattr(provider, "series", Mock(side_effect=observation))
    result = provider.rate_history(years=1, end="2024-02-29")
    assert result["requested_start"] == "2023-02-28"


def test_partial_panel_discloses_missing_series_without_fabricating_values(monkeypatch):
    def fetch(series_id, start=None, end=None):
        if series_id in {"DGS5", "DFII10"}:
            raise DataError(f"{series_id}: unavailable")
        return observation(series_id, start, end)
    provider = FredProvider(api_key="")
    monkeypatch.setattr(provider, "series", fetch)
    result = provider.rate_history(years=5, end="2024-01-03")
    assert result["available"] is True
    assert result["complete"] is False
    assert "DGS5" not in result["series"]
    assert "DFII10" not in result["series"]
    assert result["warnings"] == ["DGS5: unavailable", "DFII10: unavailable"]


def test_total_outage_has_clear_no_data_state(monkeypatch):
    provider = FredProvider(api_key="")
    monkeypatch.setattr(provider, "series", Mock(side_effect=DataError("Source unavailable")))
    result = provider.rate_history(years=5, end="2024-01-03")
    assert result["available"] is False
    assert result["complete"] is False
    assert result["series"] == {}
    assert len(result["warnings"]) == 6


@pytest.mark.parametrize("years", [0, 16, True, "5", 5.0, None])
def test_invalid_years_are_rejected_without_fetch(monkeypatch, years):
    provider = FredProvider(api_key="")
    fetch = Mock()
    monkeypatch.setattr(provider, "series", fetch)
    with pytest.raises(DataError):
        provider.rate_history(years=years, end="2024-01-03")
    fetch.assert_not_called()


def test_existing_context_schema_and_series_remain_available_without_key(monkeypatch):
    provider = FredProvider(api_key="")
    monkeypatch.setattr(provider, "series", Mock(side_effect=observation))
    result = provider.context()
    assert set(result) == {"available", "series", "warnings"}
    assert list(result["series"]) == ["DGS10", "DFII10", "CPIAUCSL"]
    assert result["available"] is True
