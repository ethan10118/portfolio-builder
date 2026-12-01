"""Historical statistics calculated from monthly time-weighted returns."""

import numpy as np


def _monthly_vector(returns):
    values = np.asarray(returns, dtype=float)
    if values.ndim != 1 or len(values) == 0:
        raise ValueError("Metrics require a nonempty vector of monthly returns.")
    if not np.isfinite(values).all() or (values <= -1).any():
        raise ValueError("Monthly returns must be finite and greater than -100%.")
    return values


def growth_index(period_returns):
    """Chain monthly returns, including the initial unit value of 1."""
    returns = _monthly_vector(period_returns)
    with np.errstate(over="ignore", under="ignore"):
        growth = np.concatenate(([1.0], np.cumprod(1 + returns)))
    if not np.isfinite(growth).all() or (growth <= 0).any():
        raise ValueError("Growth index exceeded the supported numerical range.")
    return growth


def drawdown_series(period_returns):
    growth = growth_index(period_returns)
    return growth / np.maximum.accumulate(growth) - 1


def historical_metrics(period_returns, annual_risk_free_rate=None, *, risk_free_returns=None):
    """Compute nominal monthly-sampled statistics, never from wealth deposits.

    Supply either a constant effective annual assumption or an already-aligned
    vector of monthly benchmark returns, never both. Quote conversion and date
    alignment belong to engine.risk_free, not this statistical function.
    Sharpe uses sample variability of monthly excess returns. Square-root
    annualization is descriptive and does not correct serial correlation.
    """
    returns = _monthly_vector(period_returns)
    growth = growth_index(returns)
    months = len(returns)
    standard_deviation = float(np.std(returns, ddof=1)) if months > 1 else None
    if standard_deviation is not None and standard_deviation < 1e-14:
        standard_deviation = 0.0
    sharpe = None
    monthly_risk_free = None
    benchmark = None
    if annual_risk_free_rate is not None and risk_free_returns is not None:
        raise ValueError("Supply either an annual risk-free assumption or aligned monthly benchmark returns, not both.")
    if annual_risk_free_rate is not None:
        if (isinstance(annual_risk_free_rate, bool) or not isinstance(annual_risk_free_rate, (int, float))
                or not np.isfinite(annual_risk_free_rate)
                or not -1 < annual_risk_free_rate <= 1):
            raise ValueError("The annual effective risk-free assumption must be in (-1, 1].")
        monthly_risk_free = float(np.expm1(np.log1p(annual_risk_free_rate) / 12))
        benchmark = np.full(months, monthly_risk_free)
    elif risk_free_returns is not None:
        benchmark = _monthly_vector(risk_free_returns)
        if benchmark.shape != returns.shape:
            raise ValueError("Risk-free returns must match the monthly investment-return vector exactly.")
    if benchmark is not None:
        excess = returns - benchmark
        if not np.isfinite(excess).all():
            raise ValueError("Monthly excess returns exceeded the supported numerical range.")
        excess_std = float(np.std(excess, ddof=1)) if months > 1 else 0.0
        if not np.isfinite(excess_std):
            raise ValueError("Monthly excess-return variability exceeded the supported numerical range.")
        if excess_std >= 1e-14:
            sharpe = float(np.mean(excess) / excess_std * np.sqrt(12))
    with np.errstate(over="ignore", invalid="ignore"):
        cagr = float(np.expm1(np.log(growth[-1]) * 12 / months))
    if not np.isfinite(cagr):
        raise ValueError("Annualized growth exceeded the supported numerical range.")
    return {
        "cumulative_return": float(growth[-1] - 1),
        "cagr": cagr,
        "annualized_volatility": None if standard_deviation is None else standard_deviation * float(np.sqrt(12)),
        "sharpe_ratio": sharpe,
        "max_drawdown": float(np.min(growth / np.maximum.accumulate(growth) - 1)),
        "months": months,
        "annual_risk_free_rate": annual_risk_free_rate,
        "monthly_risk_free_rate": monthly_risk_free,
        "sampling": "Monthly closing observations",
    }
