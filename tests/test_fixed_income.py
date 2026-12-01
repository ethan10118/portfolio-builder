"""Only covered nominal/real duration assumptions enter the rate scenarios."""

from datetime import date, timedelta

import numpy as np
import pytest

from engine.fixed_income import DurationError, rate_scenarios, validate_duration_inputs
from engine.portfolio import PortfolioConfig


def config():
    return PortfolioConfig.from_dict({"positions": [
        {"symbol": "BOND", "weight": 0.15},
        {"symbol": "TIPS", "weight": 0.25},
        {"symbol": "STOCK", "weight": 0.6},
    ], "initial_capital": 10_000})


def duration(symbol="BOND", value=5, yield_type="nominal", **changes):
    result = {"symbol": symbol, "duration": value, "yield_type": yield_type,
              "as_of": date.today().isoformat(), "source": "Issuer test fixture"}
    result.update(changes)
    return result


PROFILES = {"BOND": {"asset_class": "nominal_treasury"}, "TIPS": {"asset_class": "tips"},
            "STOCK": {"asset_class": "equity"}}


def test_five_year_duration_plus_one_hundred_basis_points():
    result = rate_scenarios(config(), PROFILES, [duration()])
    row = result["rows"][0]
    assert row["changes"][-1] == pytest.approx(-0.05)
    assert row["dollar_changes"][-1] == pytest.approx(-75)
    assert row["dollar_changes"][0] == pytest.approx(75)
    assert result["coverage"] == pytest.approx(0.15)


def test_nominal_and_real_axes_have_independent_correct_effects():
    result = rate_scenarios(config(), PROFILES, [duration(), duration("TIPS", 8, "real")])
    surface = np.asarray(result["surface"]["values"])
    zero = result["shocks_bps"].index(0)
    assert surface[zero, -1] == pytest.approx(-75)
    assert surface[-1, zero] == pytest.approx(-200)
    assert surface[-1, -1] == pytest.approx(-275)
    assert surface[zero, zero] == 0
    assert result["coverage"] == pytest.approx(0.4)


def test_wrong_nominal_real_classification_is_rejected():
    with pytest.raises(DurationError, match="real"):
        rate_scenarios(config(), PROFILES, [duration("TIPS", 8, "nominal")])
    with pytest.raises(DurationError, match="nominal"):
        rate_scenarios(config(), PROFILES, [duration("BOND", 5, "real")])


def test_unverified_assets_are_excluded_instead_of_treated_as_bonds():
    result = rate_scenarios(config(), PROFILES, [duration("STOCK", 5)])
    assert result["available"] is False
    assert result["coverage"] == 0
    assert result["rows"] == []
    assert result["warnings"]


def test_missing_durations_leave_feature_unavailable():
    result = rate_scenarios(config(), PROFILES, [])
    assert result["available"] is False
    assert result["coverage"] == 0
    assert result["warnings"]


def test_duplicate_or_foreign_portfolio_inputs_rejected():
    with pytest.raises(DurationError):
        validate_duration_inputs([duration(), duration()], config().symbols)
    with pytest.raises(DurationError):
        validate_duration_inputs([duration("OTHER")], config().symbols)


def test_negative_or_nonfinite_duration_rejected():
    for value in (-5, float("nan"), float("inf"), True):
        with pytest.raises(DurationError):
            validate_duration_inputs([duration(value=value)], config().symbols)


def test_duration_needs_source_and_valid_observation_date_and_stale_inputs_are_flagged():
    for changes in ({"source": ""}, {"as_of": "2024-99-99"},
                    {"as_of": (date.today() + timedelta(days=1)).isoformat()}):
        with pytest.raises(DurationError):
            validate_duration_inputs([duration(**changes)], config().symbols)
    result = rate_scenarios(config(), PROFILES, [duration(as_of="2020-01-01")])
    assert any("90 days" in warning for warning in result["warnings"])