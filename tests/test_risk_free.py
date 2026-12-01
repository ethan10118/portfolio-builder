"""Historical quote alignment and explicit cash-proxy accrual conventions."""

from datetime import date

import numpy as np
import pytest

from engine.data import DataError
from engine.risk_free import actual_actual_year_fraction, resolve_risk_free


class Rates:
    def __init__(self, observations):
        self.observations = observations
        self.calls = []

    def series(self, series_id, start=None, end=None):
        self.calls.append((series_id, start, end))
        return {"series_id": series_id, "observations": self.observations,
                "source": "FRED test fixture", "source_url": "https://fred.stlouisfed.org/series/DGS3MO",
                "retrieved_at": "2026-11-30T12:00:00+00:00"}


def quote(day, annual_percent):
    return {"date": day, "value": annual_percent}


def test_calendar_year_fraction_counts_actual_days_and_splits_leap_boundary():
    assert actual_actual_year_fraction(date(2024, 1, 31), date(2024, 2, 29)) == pytest.approx(29 / 366)
    assert actual_actual_year_fraction(date(2023, 1, 31), date(2023, 2, 28)) == pytest.approx(28 / 365)
    assert actual_actual_year_fraction(date(2023, 12, 30), date(2024, 1, 2)) == pytest.approx(2 / 365 + 1 / 366)


def test_automatic_quotes_use_previous_price_date_not_return_end_or_future_observations():
    provider = Rates([quote("2023-12-28", 5.0), quote("2024-01-30", 6.0),
                      quote("2024-01-31", 7.0), quote("2024-02-01", 99.0)])
    result = resolve_risk_free(["2023-12-29", "2024-01-31", "2024-02-29"], provider=provider)
    np.testing.assert_allclose(result.returns, [0.05 * (3 / 365 + 30 / 366), 0.07 * 29 / 366])
    metadata = result.metadata
    assert metadata["mode"] == "historical"
    assert metadata["observation_dates"] == ["2023-12-28", "2024-01-31"]
    assert metadata["annual_yields"] == [5.0, 7.0]
    assert metadata["dates"] == ["2024-01-31", "2024-02-29"]
    assert metadata["period_start_dates"] == ["2023-12-29", "2024-01-31"]
    assert metadata["monthly_returns"] == result.returns.tolist()
    assert provider.calls == [("DGS3MO", "2023-12-22", "2024-01-31")]
    assert any("latest-vintage" in message for message in metadata["warnings"])
    assert "not a realized" in metadata["methodology"]


def test_seven_day_old_quote_is_allowed_but_eight_days_is_not():
    provider = Rates([quote("2024-01-01", 5.0)])
    accepted = resolve_risk_free(["2024-01-08", "2024-02-08"], provider=provider)
    assert accepted.metadata["available"] is True
    np.testing.assert_allclose(accepted.returns, [0.05 * 31 / 366])
    refused = resolve_risk_free(["2024-01-09", "2024-02-09"], provider=provider)
    assert refused.returns is None
    assert "8 days old" in refused.metadata["reason"]


def test_any_uncovered_month_disables_the_complete_automatic_benchmark():
    provider = Rates([quote("2024-01-31", 5.0)])
    result = resolve_risk_free(["2024-01-31", "2024-02-29", "2024-03-28"], provider=provider)
    assert result.returns is None
    assert result.metadata["monthly_returns"] == []
    assert result.metadata["available"] is False
    assert "2024-02-29" in result.metadata["reason"]


def test_missing_first_quote_is_not_backfilled_from_the_future():
    provider = Rates([quote("2024-02-01", 5.0)])
    result = resolve_risk_free(["2024-01-31", "2024-02-29"], provider=provider)
    assert result.returns is None
    assert "no earlier observation" in result.metadata["reason"]


def test_missing_source_values_do_not_become_zero_rates():
    provider = Rates([quote("2024-01-30", 5.0), quote("2024-01-31", ".")])
    result = resolve_risk_free(["2024-01-31", "2024-02-29"], provider=provider)
    assert result.metadata["observation_dates"] == ["2024-01-30"]
    np.testing.assert_allclose(result.returns, [0.05 * 29 / 366])
    assert any("no zero" in message for message in result.metadata["warnings"])


def test_manual_effective_annual_assumption_overrides_provider_and_uses_old_conversion():
    provider = Rates([])
    result = resolve_risk_free(["2024-01-31", "2024-02-29", "2024-03-28"],
                               0.06, provider=provider, synthetic=True)
    np.testing.assert_allclose(result.returns, np.expm1(np.log1p(0.06) / 12))
    assert provider.calls == []
    assert result.metadata["mode"] == "manual"
    assert result.metadata["annual_yields"] == [6.0, 6.0]
    assert result.metadata["observation_dates"] == [None, None]
    assert any("synthetic" in message for message in result.metadata["warnings"])


def test_auto_demo_benchmark_is_unavailable_without_fetching_real_rates():
    provider = Rates([quote("2024-01-31", 5.0)])
    result = resolve_risk_free(["2024-01-31", "2024-02-29"], provider=provider, synthetic=True)
    assert result.returns is None
    assert provider.calls == []
    assert "synthetic" in result.metadata["reason"]


def test_provider_failure_yields_explicit_unavailability():
    class BrokenRates:
        def series(self, *args, **kwargs):
            raise DataError("FRED is unavailable.")

    result = resolve_risk_free(["2024-01-31", "2024-02-29"], provider=BrokenRates())
    assert result.returns is None
    assert "FRED is unavailable" in result.metadata["reason"]
    assert result.metadata["series_id"] == "DGS3MO"


def test_duplicate_source_dates_disable_automatic_benchmark():
    provider = Rates([quote("2024-01-31", 5.0), quote("2024-01-31", 6.0)])
    result = resolve_risk_free(["2024-01-31", "2024-02-29"], provider=provider)
    assert result.returns is None
    assert "duplicate" in result.metadata["reason"]


def test_negative_annual_yield_uses_simple_accrual_without_clipping():
    result = resolve_risk_free(["2024-01-31", "2024-02-29"],
                               provider=Rates([quote("2024-01-31", -0.5)]))
    assert result.returns[0] == pytest.approx(-0.005 * 29 / 366)


def test_invalid_price_dates_and_manual_rates_are_rejected():
    for dates in (["2024-01-31"], ["2024-02-29", "2024-01-31"], ["2024-01-31", "2024-01-31"]):
        with pytest.raises(ValueError):
            resolve_risk_free(dates)
    for value in (True, float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            resolve_risk_free(["2024-01-31", "2024-02-29"], value)


def test_wrong_provider_quote_units_disable_automatic_benchmark():
    class WrongUnits(Rates):
        def series(self, *args, **kwargs):
            result = super().series(*args, **kwargs)
            result["units"] = "Decimal annual rate"
            return result

    provider = WrongUnits([quote("2024-01-31", 0.05)])
    result = resolve_risk_free(["2024-01-31", "2024-02-29"], provider=provider)
    assert result.returns is None
    assert "units" in result.metadata["reason"]
    assert result.metadata["sha256"] is None


def test_benchmark_fingerprint_tracks_used_quotes_and_method_not_retrieval_time():
    class RefetchedRates(Rates):
        def series(self, *args, **kwargs):
            result = super().series(*args, **kwargs)
            result["retrieved_at"] = "2026-12-01T12:00:00+00:00"
            return result

    provider = Rates([quote("2024-01-31", 5.0)])
    dates = ["2024-01-31", "2024-02-29"]
    first = resolve_risk_free(dates, provider=provider)
    second = resolve_risk_free(dates, provider=provider)
    changed = resolve_risk_free(dates, provider=Rates([quote("2024-01-31", 6.0)]))
    refetched = resolve_risk_free(dates, provider=RefetchedRates([quote("2024-01-31", 5.0)]))
    manual = resolve_risk_free(dates, 0.05)
    assert len(first.metadata["sha256"]) == 64
    assert first.metadata["sha256"] == second.metadata["sha256"]
    assert first.metadata["sha256"] == refetched.metadata["sha256"]
    assert first.metadata["sha256"] != changed.metadata["sha256"]
    assert first.metadata["sha256"] != manual.metadata["sha256"]
