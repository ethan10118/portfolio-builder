"""Independent small-number checks of the complete financial conventions."""

from math import sqrt

import numpy as np
import pytest

from engine.cashflows import run_ledger
from engine.metrics import historical_metrics
from engine.portfolio import PortfolioConfig


def settings(rebalance="monthly"):
    return PortfolioConfig.from_dict({
        "positions": [{"symbol": "AAA", "weight": 0.6}, {"symbol": "BBB", "weight": 0.4}],
        "initial_capital": 100, "contribution_amount": 10, "rebalance": rebalance,
    })


def test_rebalanced_cashflow_ledger_matches_hand_valued_holdings_and_twr():
    # Month 1: 60×1.2 + 40×0.9 =108; deposit10 =>118; rebalance70.8/47.2.
    # Month 2: 70.8×0.75 +47.2×1.05 =102.66; deposit10 =>112.66.
    result = run_ledger([[0.2, -0.1], [-0.25, 0.05]], settings())
    np.testing.assert_allclose(result.wealth, [100, 118, 112.66])
    np.testing.assert_allclose(result.contributed, [100, 110, 120])
    np.testing.assert_allclose(result.period_returns, [0.08, -0.13])
    stats = historical_metrics(result.period_returns, risk_free_returns=[0.004, 0.003])
    assert stats["cumulative_return"] == pytest.approx(1.08 * 0.87 - 1)
    assert stats["cagr"] == pytest.approx((1.08 * 0.87)**6 - 1)
    assert stats["max_drawdown"] == pytest.approx(-0.13)
    expected_mean = (0.076 - 0.133) / 2
    expected_sample_deviation = abs(0.076 - (-0.133)) / sqrt(2)
    assert stats["sharpe_ratio"] == pytest.approx(expected_mean / expected_sample_deviation * sqrt(12))


def test_no_rebalancing_retains_actual_asset_values_instead_of_reusing_target_weights():
    # After month1+deposit: AAA78 and BBB40. Month2:58.5+42=100.5,
    # then deposit10 =>110.5. The period starts with118, not100 or120.
    result = run_ledger([[0.2, -0.1], [-0.25, 0.05]], settings(rebalance="none"))
    np.testing.assert_allclose(result.wealth, [100, 118, 110.5])
    assert result.period_returns[-1] == pytest.approx(100.5 / 118 - 1)
    np.testing.assert_allclose(result.final_holdings, [64.5, 46])


def test_individual_security_compounding_and_drawdown_cannot_be_replaced_by_average_returns():
    # +20% then−25% gives90 from100, not the arithmetic−2.5% per month.
    stats = historical_metrics([0.2, -0.25], risk_free_returns=[0.004, 0.003])
    assert stats["cumulative_return"] == pytest.approx(-0.1)
    assert stats["max_drawdown"] == pytest.approx(-0.25)
    assert stats["annualized_volatility"] == pytest.approx(abs(0.2 - (-0.25)) / sqrt(2) * sqrt(12))
