"""End-to-end engine contracts using only the bundled synthetic dataset."""

from copy import deepcopy
import hashlib
import json

import numpy as np
import pytest

from defaults import DEMO_CONFIG as DEFAULT_CONFIG
from engine.data import DataError, UnsupportedAssetError
from engine.providers.demo import DEMO_END_MONTH, DemoProvider
from engine.service import AnalysisService, canonical_payload


def payload(**changes):
    result = deepcopy(DEFAULT_CONFIG)
    result.update(paths=200)
    result.update(changes)
    return result


def service(provider=None):
    source = provider or DemoProvider()
    return AnalysisService(lambda mode: source, DEMO_END_MONTH)


def test_complete_default_result_has_matching_dates_anchors_and_financial_units():
    result = service().analyze(deepcopy(DEFAULT_CONFIG))
    history, future = result["history"], result["projection"]
    assert len(history["dates"]) == len(future["dates"]) == 121
    assert len(history["monthly_returns"]) == 120
    assert history["dates"][-1] == future["dates"][0] == result["as_of"]
    for series in history["asset_indices"].values():
        assert len(series) == 121
        assert series[-1] == pytest.approx(100)
    assert history["portfolio_index"][-1] == pytest.approx(100)
    assert history["wealth"][0] == 10_000
    assert future["contributed"][0] == 10_000
    for series in future["quantiles"].values():
        assert len(series) == 121
        assert series[0] == 10_000
    assert future["ending"]["contributed"] == 40_000
    np.testing.assert_allclose(np.asarray(future["heatmap"]["mass"]).sum(axis=0), 1)
    assert future["model"]["paths"] == 10_000
    assert history["net_gain"] == pytest.approx(history["wealth"][-1] - history["contributed"][-1])
    assert result["synthetic"] is True
    assert any("SYNTHETIC" in message for message in result["warnings"])
    assert history["metrics"]["sharpe_ratio"] is None
    json.dumps(result, allow_nan=False)


def test_repeated_settings_reproduce_financial_results_and_price_fingerprint():
    analyzer = service()
    first = analyzer.analyze(payload())
    second = analyzer.analyze(payload())
    assert first["run_id"] != second["run_id"]
    assert first["history"] == second["history"]
    assert first["projection"] == second["projection"]
    assert first["input_snapshot"] == second["input_snapshot"]
    snapshot = {key: first["input_snapshot"][key] for key in ("symbols", "dates", "returns")}
    expected = hashlib.sha256(json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    assert first["input_snapshot"]["sha256"] == expected


def test_missing_optional_profile_preserves_complete_price_analysis():
    class NoProfiles(DemoProvider):
        def profile(self, symbol):
            raise DataError("Optional provider metadata is unavailable.")

    result = service(NoProfiles()).analyze(payload())
    assert len(result["history"]["dates"]) == 121
    assert len(result["projection"]["dates"]) == 121
    assert any("exposure metadata unavailable" in warning for warning in result["warnings"])
    assert result["exposure"]["equity_weight"] is None


def test_unsupported_instrument_profile_is_not_treated_as_optional_missing_data():
    class UnsupportedProfile(DemoProvider):
        def profile(self, symbol):
            raise UnsupportedAssetError("Leveraged instrument is outside the supported universe.")

    with pytest.raises(UnsupportedAssetError):
        service(UnsupportedProfile()).analyze(payload())


def test_canonical_payload_preserves_clean_duration_and_exact_configuration():
    canonical = canonical_payload(payload(name=" Example ", duration_inputs=[{
        "symbol": " ief ", "duration": 5, "yield_type": "nominal",
        "as_of": "2024-12-31", "source": " Issuer document ",
    }]))
    assert canonical["name"] == "Example"
    assert canonical["positions"] == DEFAULT_CONFIG["positions"]
    assert canonical["duration_inputs"] == [{
        "symbol": "IEF", "duration": 5.0, "yield_type": "nominal",
        "as_of": "2024-12-31", "source": "Issuer document",
    }]


def test_assumed_risk_free_rate_is_explicit_and_not_misrepresented_as_market_data():
    result = service().analyze(payload(risk_free_rate=0.03))
    assert result["history"]["metrics"]["sharpe_ratio"] is not None
    assert any("constant 3.00%" in message for message in result["warnings"])


def test_synthetic_csv_inputs_keep_the_synthetic_label_outside_demo_mode():
    result = service().analyze(payload(data_mode="csv", end_month=DEMO_END_MONTH))
    assert result["synthetic"] is True
    assert all(item["synthetic"] for item in result["provenance"])


def test_extreme_duration_integer_is_a_validation_error():
    with pytest.raises(ValueError, match="duration"):
        canonical_payload(payload(duration_inputs=[{
            "symbol": "IEF", "duration": 10**400, "yield_type": "nominal",
            "as_of": "2024-12-31", "source": "Test source",
        }]))


def test_selected_asset_statistics_use_each_securitys_aligned_returns():
    result = service().analyze(payload(risk_free_rate=0.03))
    history = result["history"]
    assert set(history["asset_metrics"]) == {position["symbol"] for position in DEFAULT_CONFIG["positions"]}
    returns = np.asarray(result["input_snapshot"]["returns"])
    cash = np.expm1(np.log1p(0.03) / 12)
    for index, symbol in enumerate(result["input_snapshot"]["symbols"]):
        stats = history["asset_metrics"][symbol]
        column = returns[:, index]
        growth = np.r_[1.0, np.cumprod(1 + column)]
        excess = column - cash
        assert stats["name"]
        assert stats["months"] == 120
        assert stats["cumulative_return"] == pytest.approx(growth[-1] - 1)
        assert stats["cagr"] == pytest.approx(growth[-1] ** 0.1 - 1)
        assert stats["max_drawdown"] == pytest.approx(np.min(growth / np.maximum.accumulate(growth) - 1))
        assert stats["sharpe_ratio"] == pytest.approx(excess.mean() / excess.std(ddof=1) * np.sqrt(12))
    assert history["risk_free"]["mode"] == "manual"
    np.testing.assert_allclose(history["risk_free"]["monthly_returns"], cash)


def test_automatic_benchmark_is_shared_by_portfolio_and_assets_for_nonsynthetic_prices():
    from dataclasses import replace
    import pandas as pd
    from engine.data import AssetHistory

    class PriceFixture(DemoProvider):
        def fetch(self, symbol, start, end):
            history = super().fetch(symbol, start, end)
            # This isolated test deliberately exercises the nonsynthetic branch.
            # Its fixture prices still are not represented as real market data.
            return AssetHistory(replace(history.info, synthetic=False), history.prices)

    class DailyRates:
        def series(self, series_id, start=None, end=None):
            dates = pd.date_range(start, end, freq="D")
            return {"series_id": series_id,
                    "observations": [{"date": day.date().isoformat(), "value": 1 + i / 10_000}
                                     for i, day in enumerate(dates)],
                    "source": "FRED interface test fixture", "retrieved_at": "2026-11-30T12:00:00+00:00"}

    analyzer = AnalysisService(lambda mode: PriceFixture(), DEMO_END_MONTH, risk_free_provider=DailyRates())
    result = analyzer.analyze(payload(data_mode="csv", end_month=DEMO_END_MONTH))
    benchmark = result["history"]["risk_free"]
    assert benchmark["mode"] == "historical"
    cash = np.asarray(benchmark["monthly_returns"])
    assert len(cash) == 120
    portfolio_returns = np.asarray(result["history"]["monthly_returns"])
    excess = portfolio_returns - cash
    assert result["history"]["metrics"]["sharpe_ratio"] == pytest.approx(excess.mean() / excess.std(ddof=1) * np.sqrt(12))
    asset_returns = np.asarray(result["input_snapshot"]["returns"])
    for column, symbol in enumerate(result["input_snapshot"]["symbols"]):
        excess = asset_returns[:, column] - cash
        assert result["history"]["asset_metrics"][symbol]["sharpe_ratio"] == pytest.approx(excess.mean() / excess.std(ddof=1) * np.sqrt(12))
    assert all(observed <= start for observed, start in zip(benchmark["observation_dates"], benchmark["period_start_dates"]))


def test_demo_auto_sharpe_remains_unavailable_for_portfolio_and_selected_assets():
    class MustNotFetch:
        def series(self, *args, **kwargs):
            raise AssertionError("Synthetic returns must not fetch historical market rates.")

    analyzer = AnalysisService(lambda mode: DemoProvider(), DEMO_END_MONTH, risk_free_provider=MustNotFetch())
    result = analyzer.analyze(payload())
    assert result["history"]["risk_free"]["mode"] == "unavailable"
    assert "synthetic" in result["history"]["risk_free"]["reason"]
    assert result["history"]["metrics"]["sharpe_ratio"] is None
    assert all(stats["sharpe_ratio"] is None for stats in result["history"]["asset_metrics"].values())
