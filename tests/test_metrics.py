"""Metrics use investment returns and include the initial drawdown anchor."""

import numpy as np
import pytest

from engine.cashflows import run_ledger
from engine.metrics import drawdown_series, growth_index, historical_metrics
from engine.portfolio import PortfolioConfig


def test_hand_calculated_drawdown():
    returns = [0.2, -0.25]
    np.testing.assert_allclose(growth_index(returns), [1, 1.2, 0.9])
    np.testing.assert_allclose(drawdown_series(returns), [0, 0, -0.25])
    assert historical_metrics(returns)["max_drawdown"] == pytest.approx(-0.25)


def test_initial_loss_is_a_drawdown():
    assert historical_metrics([-0.2, 0])["max_drawdown"] == pytest.approx(-0.2)


def test_annualization_and_sample_standard_deviation():
    returns = np.array([0.01, -0.02, 0.03] * 4)
    stats = historical_metrics(returns)
    expected_growth = np.prod(1 + returns)
    assert stats["cumulative_return"] == pytest.approx(expected_growth - 1)
    assert stats["cagr"] == pytest.approx(expected_growth - 1)
    assert stats["annualized_volatility"] == pytest.approx(returns.std(ddof=1) * np.sqrt(12))


def test_sharpe_uses_matching_monthly_effective_rate():
    returns = np.array([0.03, -0.01, 0.02, 0.00])
    annual = 0.06
    monthly = (1 + annual)**(1 / 12) - 1
    stats = historical_metrics(returns, annual)
    excess = returns - monthly
    assert stats["monthly_risk_free_rate"] == pytest.approx(monthly)
    assert stats["sharpe_ratio"] == pytest.approx(excess.mean() / excess.std(ddof=1) * np.sqrt(12))


def test_missing_rate_and_zero_variance_have_no_sharpe():
    assert historical_metrics([0.1, -0.1])["sharpe_ratio"] is None
    stats = historical_metrics([0.01] * 60, 0)
    assert stats["sharpe_ratio"] is None
    assert stats["annualized_volatility"] == 0
    assert stats["cagr"] == pytest.approx(1.01**12 - 1)


def test_single_return_has_no_sample_volatility_or_sharpe():
    stats = historical_metrics([0.1], 0)
    assert stats["sharpe_ratio"] is None
    assert stats["annualized_volatility"] is None


def test_deposits_do_not_hide_losses_or_create_returns():
    config = PortfolioConfig.from_dict({
        "positions": [{"symbol": "AAA", "weight": 1}],
        "initial_capital": 100,
        "contribution_amount": 100,
    })
    ledger = run_ledger([[-0.1], [-0.1]], config)
    assert ledger.wealth[-1] > ledger.wealth[0]
    stats = historical_metrics(ledger.period_returns)
    assert stats["cumulative_return"] == pytest.approx(-0.19)
    assert stats["max_drawdown"] == pytest.approx(-0.19)


@pytest.mark.parametrize("returns", [[], [[0.1]], [float("nan")], [-1]])
def test_bad_metric_inputs_fail(returns):
    with pytest.raises(ValueError):
        historical_metrics(returns)


def test_sharpe_uses_the_sample_deviation_of_aligned_excess_returns():
    returns = np.array([0.03, -0.01, 0.02, 0.00])
    benchmark = np.array([0.001, 0.004, 0.002, 0.003])
    excess = returns - benchmark
    stats = historical_metrics(returns, risk_free_returns=benchmark)
    assert stats["sharpe_ratio"] == pytest.approx(excess.mean() / excess.std(ddof=1) * np.sqrt(12))
    assert stats["annual_risk_free_rate"] is None
    assert stats["monthly_risk_free_rate"] is None
    # Changing the benchmark changes Sharpe, not the asset's own return or risk.
    no_benchmark = historical_metrics(returns)
    for key in ("cagr", "cumulative_return", "annualized_volatility", "max_drawdown"):
        assert stats[key] == no_benchmark[key]


@pytest.mark.parametrize("benchmark", [[0.001], [[0.001, 0.002]], [0.001, float("nan")],
                                       [0.001, float("inf")], [0.001, -1], 0.001])
def test_monthly_benchmark_must_be_a_valid_aligned_vector(benchmark):
    with pytest.raises(ValueError):
        historical_metrics([0.03, -0.01], risk_free_returns=benchmark)


def test_ambiguous_annual_and_monthly_benchmark_inputs_are_rejected():
    with pytest.raises(ValueError, match="not both"):
        historical_metrics([0.01, 0.02], 0.03, risk_free_returns=[0.001, 0.001])


def test_zero_excess_variance_omits_sharpe_even_when_raw_returns_vary():
    stats = historical_metrics([0.01, 0.02, 0.03], risk_free_returns=[0.005, 0.015, 0.025])
    assert stats["annualized_volatility"] > 0
    assert stats["sharpe_ratio"] is None
