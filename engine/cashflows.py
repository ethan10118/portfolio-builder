"""One holdings ledger for both historical and simulated returns.

Within a month: apply each asset's return, add that month's deposit at target
weights, then rebalance if scheduled. All intervals are elapsed months from
inception, rather than calendar-quarter labels.
"""

from dataclasses import dataclass

import numpy as np

from engine.portfolio import PortfolioConfig


INTERVALS = {"monthly": 1, "quarterly": 3, "annual": 12}


@dataclass(frozen=True)
class LedgerResult:
    wealth: np.ndarray
    contributed: np.ndarray
    period_returns: np.ndarray
    final_holdings: np.ndarray


def contribution_schedule(months, amount, frequency):
    """Return one end-of-month external deposit for each elapsed month."""
    if type(months) is not int or months < 1:
        raise ValueError("A contribution schedule needs at least one month.")
    if frequency not in INTERVALS:
        raise ValueError("Unsupported contribution frequency.")
    if isinstance(amount, bool) or not np.isfinite(amount) or amount < 0:
        raise ValueError("Contribution amount must be nonnegative and finite.")
    deposits = np.zeros(months, dtype=float)
    deposits[INTERVALS[frequency] - 1::INTERVALS[frequency]] = amount
    return deposits


def validate_returns(returns):
    """Validate simple returns from strictly positive adjusted prices.

Exact total losses are excluded in this MVP; zero-wealth recovery needs an
explicit unitization convention. Provider prices and bootstrap draws obey
the same strictly-greater-than-minus-one contract.
"""
    values = np.asarray(returns, dtype=float)
    if values.ndim not in (2, 3) or any(size == 0 for size in values.shape):
        raise ValueError("Returns must be periods × assets or paths × periods × assets.")
    if not np.isfinite(values).all() or (values <= -1).any():
        raise ValueError("Every simple return must be finite and greater than -100%.")
    return values


def run_ledger(returns, config: PortfolioConfig):
    """Calculate portfolio wealth and returns without adding deposits to profit.

Single histories return one-dimensional wealth/returns; path tensors return
two-dimensional wealth/returns. Contributed capital is shared across paths.
The input arrays and configuration are never modified.
"""
    values = validate_returns(returns)
    single_path = values.ndim == 2
    if single_path:
        values = values[np.newaxis, :, :]
    path_count, months, asset_count = values.shape
    weights = config.weights
    if len(weights) != asset_count:
        raise ValueError("Return columns must match the configured asset order.")
    if not np.isfinite(weights).all() or (weights <= 0).any() or not np.isclose(weights.sum(), 1):
        raise ValueError("Portfolio weights must be positive and sum to one.")
    if not np.isfinite(config.initial_capital) or config.initial_capital <= 0:
        raise ValueError("Initial capital must be positive and finite.")
    if config.rebalance not in (*INTERVALS, "none"):
        raise ValueError("Unsupported rebalancing frequency.")
    deposits = contribution_schedule(months, config.contribution_amount, config.contribution_frequency)
    contributed = config.initial_capital + np.concatenate(([0.0], np.cumsum(deposits)))
    holdings = np.broadcast_to(config.initial_capital * weights, (path_count, asset_count)).copy()
    wealth = np.empty((path_count, months + 1), dtype=float)
    period_returns = np.empty((path_count, months), dtype=float)
    wealth[:, 0] = config.initial_capital
    rebalance_interval = INTERVALS.get(config.rebalance)

    for month in range(months):
        with np.errstate(over="ignore", invalid="ignore", under="ignore"):
            holdings *= 1 + values[:, month, :]
        before_flow = holdings.sum(axis=1)
        if not np.isfinite(before_flow).all() or (before_flow <= 0).any():
            raise ValueError("Portfolio value overflowed or reached numerical zero.")
        # The denominator is the preceding post-flow value; the numerator is
        # this period's PRE-flow value. Deposits cannot create a return.
        period_returns[:, month] = before_flow / wealth[:, month] - 1
        holdings += deposits[month] * weights
        end_value = before_flow + deposits[month]
        if not np.isfinite(end_value).all():
            raise ValueError("Portfolio value overflowed.")
        if rebalance_interval and (month + 1) % rebalance_interval == 0:
            holdings = end_value[:, np.newaxis] * weights
        wealth[:, month + 1] = end_value

    if not np.isfinite(period_returns).all():
        raise ValueError("Portfolio returns could not be represented numerically.")
    if single_path:
        return LedgerResult(wealth[0], contributed, period_returns[0], holdings[0])
    return LedgerResult(wealth, contributed, period_returns, holdings)