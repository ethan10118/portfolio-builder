"""Explicit monthly cash benchmarks for descriptive historical Sharpe ratios.

DGS3MO is a quoted Treasury yield, not a bill total-return index. The automatic
benchmark is therefore a yield-derived cash proxy with a documented simple
ACT/ACT accrual convention. No yield observation after a period's start is
used. Latest-vintage data still cannot establish historical publication-time
availability or reconstruct an executable Treasury-bill strategy.
"""

from bisect import bisect_right
from calendar import isleap
from dataclasses import dataclass
from datetime import date, timedelta
import hashlib
import json
import math

import numpy as np
import pandas as pd

from engine.data import DataError


SERIES_ID = "DGS3MO"
SOURCE_URL = "https://fred.stlouisfed.org/series/DGS3MO"
MAX_OBSERVATION_AGE_DAYS = 7
PROXY_METHODOLOGY = (
    "For each monthly price interval, select the latest valid DGS3MO observation "
    "on or before the previous price date, at most 7 calendar days old. Convert "
    "its annual quote from percent to a decimal and multiply by the ACT/ACT "
    "calendar-year fraction: sum actual days in each year divided by 365 or 366. "
    "The interval includes its start date and excludes its end date. The quote "
    "is held constant within that interval; accrual is simple, not compounded "
    "within the month. This is a 3-month Treasury yield-derived cash proxy, "
    "not a realized bill total-return series or exact security-pricing model."
)
VINTAGE_WARNING = (
    "Automatic Sharpe uses latest-vintage FRED observations. The date cutoff "
    "prevents using later observation dates but does not reconstruct the "
    "publication time or the data vintage available to an investor."
)


@dataclass(frozen=True)
class RiskFreeBenchmark:
    returns: np.ndarray | None
    metadata: dict


def actual_actual_year_fraction(start: date, end: date) -> float:
    """Calendar-year ACT/ACT fraction for the half-open interval [start, end)."""
    if type(start) is not date or type(end) is not date or start >= end:
        raise ValueError("Accrual dates must be increasing calendar dates.")
    fraction = 0.0
    current = start
    while current < end:
        boundary = end if current.year == end.year else date(current.year + 1, 1, 1)
        fraction += (boundary - current).days / (366 if isleap(current.year) else 365)
        current = boundary
    return fraction


def _period_dates(price_dates):
    try:
        dates = pd.DatetimeIndex(price_dates)
    except (TypeError, ValueError) as exc:
        raise ValueError("Risk-free alignment needs valid price observation dates.") from exc
    if len(dates) < 2 or dates.hasnans:
        raise ValueError("Risk-free alignment needs at least two valid price dates.")
    dates = dates.tz_localize(None).normalize()
    if dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError("Risk-free alignment needs unique, increasing price dates.")
    return list(dates.date)


def _metadata(dates):
    return {
        "mode": "unavailable", "available": False,
        "label": "Risk-free benchmark unavailable", "reason": None,
        "source": None, "source_url": None, "series_id": None,
        "methodology": None, "dates": [value.isoformat() for value in dates[1:]],
        "period_start_dates": [value.isoformat() for value in dates[:-1]],
        "observation_dates": [], "annual_yields": [],
        "annual_yield_units": "Percent per year", "yield_convention": None,
        "monthly_returns": [], "day_count_fractions": [],
        "retrieved_at": None, "sha256": None, "warnings": [],
    }


def _unavailable(metadata, reason):
    metadata["reason"] = reason
    metadata["warnings"] = [f"Sharpe is omitted: {reason}"]
    return RiskFreeBenchmark(None, metadata)


def _available(returns, metadata):
    """Fingerprint the exact benchmark inputs/convention, not retrieval time."""
    inputs = {key: metadata[key] for key in (
        "mode", "series_id", "methodology", "dates", "period_start_dates",
        "observation_dates", "annual_yields", "annual_yield_units",
        "yield_convention", "day_count_fractions", "monthly_returns",
    )}
    metadata["sha256"] = hashlib.sha256(json.dumps(
        inputs, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()).hexdigest()
    return RiskFreeBenchmark(returns, metadata)


def _observations(payload):
    if not isinstance(payload, dict) or payload.get("series_id") != SERIES_ID:
        raise ValueError("The rate provider did not identify the DGS3MO series.")
    if "units" in payload and payload["units"] != "Percent per year":
        raise ValueError("DGS3MO quote units must be Percent per year.")
    raw = payload.get("observations")
    if not isinstance(raw, list) or not raw:
        raise ValueError("DGS3MO returned no observations.")
    observations, seen = [], set()
    skipped = 0
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("DGS3MO returned a malformed observation.")
        try:
            observed = date.fromisoformat(item["date"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("DGS3MO returned an invalid observation date.") from exc
        if observed in seen:
            raise ValueError("DGS3MO returned duplicate observation dates.")
        seen.add(observed)
        value = item.get("value")
        if value is None or value == ".":
            skipped += 1
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("DGS3MO returned a nonnumeric annual yield.")
        try:
            value = float(value)
        except (ValueError, OverflowError) as exc:
            raise ValueError("DGS3MO returned an invalid annual yield.") from exc
        if not math.isfinite(value):
            skipped += 1
            continue
        observations.append((observed, value))
    if not observations:
        raise ValueError("DGS3MO returned no valid annual yields.")
    return sorted(observations), skipped


def resolve_risk_free(price_dates, annual_assumption=None, *, provider=None, synthetic=False):
    """Resolve one benchmark for the portfolio and every selected asset.

    Manual effective annual assumptions preserve the original equal-month
    conversion. Otherwise use the historical proxy only for nonsynthetic
    histories. Incomplete/stale coverage disables the entire automatic Sharpe
    calculation; rates are never backfilled from the future or filled with zero.
    """
    dates = _period_dates(price_dates)
    metadata = _metadata(dates)
    months = len(dates) - 1
    if annual_assumption is not None:
        if (isinstance(annual_assumption, bool) or not isinstance(annual_assumption, (int, float))
                or not -1 < annual_assumption <= 1):
            raise ValueError("The manual effective annual risk-free assumption must be in (-1, 1].")
        annual_assumption = float(annual_assumption)
        monthly = float(np.expm1(np.log1p(annual_assumption) / 12))
        returns = np.full(months, monthly)
        metadata.update({
            "mode": "manual", "available": True,
            "label": "Constant effective annual assumption",
            "source": "User-supplied assumption", "yield_convention": "effective_annual_assumption",
            "annual_effective_rate": annual_assumption,
            "methodology": "A constant effective annual assumption converted to each monthly return as (1 + annual_rate)^(1/12) - 1; equal monthly periods.",
            "observation_dates": [None] * months,
            "annual_yields": [annual_assumption * 100] * months,
            "monthly_returns": returns.tolist(), "day_count_fractions": [1 / 12] * months,
            "warnings": [f"Sharpe uses your constant {annual_assumption:.2%} annual effective risk-free assumption, not a measured historical Treasury return."],
        })
        if synthetic:
            metadata["warnings"].append("The manual-assumption Sharpe is calculated on synthetic asset returns, not market performance.")
        return _available(returns, metadata)

    if synthetic:
        return _unavailable(metadata, "automatic historical Treasury rates are not paired with synthetic demo returns. Enter an explicit manual assumption to illustrate Sharpe on these fixtures.")
    metadata.update({
        "source": "Federal Reserve Board H.15 via FRED", "source_url": SOURCE_URL,
        "series_id": SERIES_ID, "yield_convention": "annual_investment_basis_quote",
        "methodology": PROXY_METHODOLOGY,
        "max_observation_age_days": MAX_OBSERVATION_AGE_DAYS,
        "latest_vintage": True,
    })
    if provider is None:
        return _unavailable(metadata, "the automatic DGS3MO provider is unavailable; supply the historical rate source or an explicit manual assumption.")

    start = (dates[0] - timedelta(days=MAX_OBSERVATION_AGE_DAYS)).isoformat()
    end = dates[-2].isoformat()
    try:
        payload = provider.series(SERIES_ID, start=start, end=end)
        observations, skipped = _observations(payload)
    except (DataError, TypeError, ValueError) as exc:
        return _unavailable(metadata, f"automatic DGS3MO data could not be used. {exc}")
    metadata.update({"source": payload.get("source") or metadata["source"],
                     "source_url": payload.get("source_url") or SOURCE_URL,
                     "retrieved_at": payload.get("retrieved_at"),
                     "requested_start": start, "requested_end": end})
    observed_dates = [item[0] for item in observations]
    selected, missing = [], []
    for period_start in dates[:-1]:
        index = bisect_right(observed_dates, period_start) - 1
        if index < 0:
            missing.append(f"{period_start.isoformat()} (no earlier observation)")
        elif (period_start - observed_dates[index]).days > MAX_OBSERVATION_AGE_DAYS:
            age = (period_start - observed_dates[index]).days
            missing.append(f"{period_start.isoformat()} (latest observation is {age} days old)")
        else:
            selected.append(observations[index])
    if missing:
        metadata["missing_period_starts"] = missing
        return _unavailable(metadata, "DGS3MO does not cover every period start within the 7-day freshness limit: "
                            + "; ".join(missing[:3]) + ("; additional gaps omitted." if len(missing) > 3 else "."))

    fractions = [actual_actual_year_fraction(a, b) for a, b in zip(dates[:-1], dates[1:])]
    yields = np.array([value for _, value in selected], dtype=float)
    with np.errstate(over="ignore", invalid="ignore"):
        returns = yields / 100 * np.asarray(fractions)
    if not np.isfinite(returns).all() or (returns <= -1).any():
        return _unavailable(metadata, "DGS3MO quotes produced invalid monthly cash-proxy returns.")
    warnings = [
        "Sharpe uses a 3-month Treasury yield-derived cash proxy with simple ACT/ACT accrual, not a realized Treasury-bill total-return series.",
        VINTAGE_WARNING,
    ]
    if skipped:
        warnings.append(f"Ignored {skipped} missing or nonfinite source rate observations; no zero values were substituted.")
    metadata.update({
        "mode": "historical", "available": True,
        "label": "3-month Treasury yield-derived cash proxy",
        "observation_dates": [day.isoformat() for day, _ in selected],
        "annual_yields": yields.tolist(), "day_count_fractions": fractions,
        "monthly_returns": returns.tolist(), "warnings": warnings,
    })
    return _available(returns, metadata)
