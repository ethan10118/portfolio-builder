"""Hand-calculated accounting cases, including contribution/rebalance order."""

from dataclasses import replace

import numpy as np
import pytest

from engine.cashflows import contribution_schedule, run_ledger
from engine.portfolio import PortfolioConfig


def config(**changes):
    base = {"positions": [{"symbol": "AAA", "weight": 0.6}, {"symbol": "BBB", "weight": 0.4}]}
    base.update(changes)
    return PortfolioConfig.from_dict(base)


def test_zero_returns_with_twelve_deposits():
    result = run_ledger(np.zeros((12, 2)), config(contribution_amount=100))
    assert result.wealth[-1] == pytest.approx(11_200)
    assert result.contributed[-1] == 11_200
    np.testing.assert_allclose(result.period_returns, 0, atol=1e-14)
    np.testing.assert_allclose(result.wealth, result.contributed)


def test_mixed_assets_return_four_percent():
    result = run_ledger([[0.10, -0.05]], config())
    assert result.wealth.tolist() == pytest.approx([10_000, 10_400])
    assert result.period_returns[0] == pytest.approx(0.04)


def test_end_of_month_deposit_earns_no_same_month_return():
    result = run_ledger([[0.1, 0.1], [0.1, 0.1]], config(initial_capital=100, contribution_amount=10))
    assert result.wealth.tolist() == pytest.approx([100, 120, 142])
    assert result.contributed.tolist() == [100, 110, 120]
    assert result.period_returns.tolist() == pytest.approx([0.1, 0.1])


def test_buy_and_hold_drift_differs_from_monthly_rebalancing():
    returns = [[0.5, 0], [-0.5, 0]]
    monthly = run_ledger(returns, config(initial_capital=100, rebalance="monthly"))
    drift = run_ledger(returns, config(initial_capital=100, rebalance="none"))
    assert monthly.wealth[-1] == pytest.approx(91)
    assert drift.wealth[-1] == pytest.approx(85)


def test_deposits_follow_target_weights_even_without_rebalancing():
    result = run_ledger([[0.5, 0]], config(initial_capital=100, contribution_amount=10, rebalance="none"))
    assert result.final_holdings.tolist() == pytest.approx([96, 44])
    assert result.period_returns[0] == pytest.approx(0.3)


def test_quarterly_deposits_and_rebalance_at_end_of_third_month():
    result = run_ledger([[0.5, 0], [0, 0], [0, 0], [0.1, 0]],
                        config(initial_capital=100, contribution_amount=10,
                               contribution_frequency="quarterly", rebalance="quarterly"))
    assert result.wealth.tolist() == pytest.approx([100, 130, 130, 140, 148.4])
    assert result.contributed.tolist() == [100, 100, 100, 110, 110]
    assert result.period_returns[-1] == pytest.approx(0.06)


def test_annual_deposit_first_occurs_at_month_twelve():
    deposits = contribution_schedule(13, 100, "annual")
    assert np.flatnonzero(deposits).tolist() == [11]
    assert deposits.sum() == 100


def test_vectorized_paths_match_individual_ledgers_and_leave_inputs_alone():
    returns = np.array([[[0.1, -0.05], [0.0, 0.2]], [[-0.2, 0.05], [0.3, -0.1]]])
    original = returns.copy()
    settings = config(contribution_amount=100, rebalance="none")
    many = run_ledger(returns, settings)
    for path in range(2):
        one = run_ledger(returns[path], settings)
        np.testing.assert_allclose(many.wealth[path], one.wealth)
        np.testing.assert_allclose(many.period_returns[path], one.period_returns)
        np.testing.assert_allclose(many.final_holdings[path], one.final_holdings)
    np.testing.assert_array_equal(returns, original)


@pytest.mark.parametrize("returns", [[], [0.1, 0.2], [[float("nan"), 0]],
                                    [[float("inf"), 0]], [[-1, 0]], [[-1.1, 0]], [[0.1]]])
def test_invalid_returns_fail(returns):
    with pytest.raises(ValueError):
        run_ledger(returns, config())


def test_direct_config_invalid_weight_guard():
    with pytest.raises(ValueError):
        run_ledger([[0, 0]], replace(config(), initial_capital=0))


def test_single_asset_is_supported():
    settings = config(positions=[{"symbol": "AAA", "weight": 1}])
    result = run_ledger([[0.1], [-0.1]], settings)
    assert result.wealth[-1] == pytest.approx(9_900)