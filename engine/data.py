"""Provider-independent monthly data validation; no missing-price imputation."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

import exchange_calendars as xcals
import numpy as np
import pandas as pd


class DataError(ValueError):
    """Market data cannot be used safely for the requested analysis."""


class UnsupportedAssetError(DataError):
    """A confirmed eligibility failure must not become optional missing metadata."""


# Initial supported universe: USD stocks and ETFs on common US venues.
US_EXCHANGES = {"NYSE", "NASDAQ", "NYSE_AMERICAN", "NYSE_ARCA", "CBOE_BZX"}


@dataclass(frozen=True)
class AssetInfo:
    symbol: str
    name: str
    currency: str
    instrument_type: str
    exchange: str
    source: str
    retrieved_at: datetime
    adjustment: str = "Dividend- and split-adjusted close"
    synthetic: bool = False


@dataclass(frozen=True)
class AssetHistory:
    info: AssetInfo
    prices: pd.Series


class HistoryProvider(Protocol):
    def fetch(self, symbol: str, start: date, end: date) -> AssetHistory:
        """Fetch daily adjusted closes; start inclusive, end exclusive."""
        ...


def provider_map(provider, function, symbols):
    """Bound independent provider work and retain the caller's symbol order.

    Only adapters that explicitly opt in run concurrently. User-supplied
    providers and test fixtures remain sequential unless they declare support.
    This bounds requests, not an overall wall-clock deadline: each adapter is
    still responsible for finite network request timeouts.
    """
    requested = getattr(provider, "parallel_requests", 1)
    workers = min(requested, 3, len(symbols)) if type(requested) is int and requested > 0 else 1
    if workers <= 1:
        return [function(symbol) for symbol in symbols]
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="market-data") as executor:
        return list(executor.map(function, symbols))


@dataclass(frozen=True)
class MonthlyData:
    prices: pd.DataFrame
    returns: pd.DataFrame
    assets: dict[str, AssetInfo]

    @property
    def as_of(self) -> pd.Timestamp:
        return self.prices.index[-1]


def normalize_symbols(symbols: list[str]) -> list[str]:
    if not isinstance(symbols, (list, tuple)) or not symbols:
        raise DataError("Select at least one asset as a list of tickers.")

    cleaned = []
    for symbol in symbols:
        if not isinstance(symbol, str):
            raise DataError("Every ticker must be text.")
        symbol = symbol.strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol):
            raise DataError(f"Invalid ticker: {symbol!r}")
        if symbol in cleaned:
            raise DataError(f"Duplicate ticker: {symbol}")
        cleaned.append(symbol)

    return cleaned


def month_end_sessions(months: int, end_month: str | None = None) -> pd.DatetimeIndex:
    """Return months + 1 actual US exchange closes, excluding partial months."""
    if type(months) is not int or not 1 <= months <= 180:
        raise DataError("History must contain 1 to 180 monthly returns.")

    latest = pd.Period(pd.Timestamp.now(tz="America/New_York").date(), freq="M") - 1
    if end_month is None:
        last = latest
    else:
        if not isinstance(end_month, str) or not re.fullmatch(r"\d{4}-\d{2}", end_month):
            raise DataError("Use YYYY-MM for the end month.")
        try:
            last = pd.Period(end_month, freq="M")
        except ValueError as exc:
            raise DataError("Invalid end month.") from exc
        if last > latest:
            raise DataError("The end month must be complete.")

    periods = pd.period_range(last - months, last, freq="M")
    start = periods[0].start_time.normalize()
    end = periods[-1].end_time.normalize()

    # Pad the calendar so a weekend or holiday at either edge is safe.
    calendar = xcals.get_calendar(
        "XNYS", start=start - pd.Timedelta(days=7),
        end=end + pd.Timedelta(days=7)
    )
    sessions = calendar.sessions_in_range(start, end)
    ends = sessions.to_series().groupby(sessions.to_period("M")).last()
    if not ends.index.equals(periods):
        raise DataError("Could not establish every requested month-end session.")
    return pd.DatetimeIndex(ends.to_numpy(), name="date")


def validate_history(history: AssetHistory, symbol: str,
                     dates: pd.DatetimeIndex) -> pd.Series:
    """Validate the actual observations needed by our monthly model."""
    info = history.info
    if info.symbol != symbol:
        raise DataError(f"Provider returned the wrong symbol for {symbol}.")
    if info.currency != "USD":
        raise DataError(f"{symbol}: only USD-denominated assets are supported.")
    if info.instrument_type not in {"EQUITY", "ETF"}:
        raise DataError(f"{symbol}: unsupported instrument type.")
    if info.exchange not in US_EXCHANGES:
        raise DataError(f"{symbol}: unsupported or unknown US exchange.")

    if not isinstance(history.prices, pd.Series):
        raise DataError(f"{symbol}: price history must be a Series.")
    prices = history.prices.copy()
    if not isinstance(prices.index, pd.DatetimeIndex):
        raise DataError(f"{symbol}: price data must have a date index.")
    # Preserve exchange-local calendar dates, not UTC-converted dates.
    prices.index = prices.index.tz_localize(None).normalize()
    if prices.index.hasnans or prices.index.has_duplicates:
        raise DataError(f"{symbol}: invalid or duplicate trading dates.")

    # No forward fill and no substitution of an earlier trading day.
    try:
        monthly = pd.to_numeric(prices.reindex(dates), errors="raise")
        monthly = monthly.astype(float)
    except (TypeError, ValueError) as exc:
        raise DataError(f"{symbol}: nonnumeric monthly prices.") from exc

    invalid = ~np.isfinite(monthly.to_numpy()) | (monthly.to_numpy() <= 0)
    if invalid.any():
        missing = dates[invalid].strftime("%Y-%m-%d").tolist()
        preview = ", ".join(missing[:5])
        raise DataError(
            f"{symbol}: missing or invalid month-end price(s): {preview}. "
            "Choose a shorter complete history or another asset."
        )
    return monthly.rename(symbol)


def load_monthly_data(symbols: list[str], months: int,
                      provider: HistoryProvider,
                      end_month: str | None = None) -> MonthlyData:
    """Return aligned monthly adjusted closes and simple total returns."""
    symbols = normalize_symbols(symbols)
    dates = month_end_sessions(months, end_month)

    # Fetch only the date interval needed by the monthly engine.
    start = dates[0].date()
    end = (dates[-1] + pd.Timedelta(days=1)).date()

    def fetch_validated(symbol):
        history = provider.fetch(symbol, start, end)
        return validate_history(history, symbol, dates), history.info

    fetched = provider_map(provider, fetch_validated, symbols)
    columns = [prices for prices, _ in fetched]
    assets = {symbol: info for symbol, (_, info) in zip(symbols, fetched)}

    prices = pd.concat(columns, axis=1)
    returns = prices.pct_change(fill_method=None).iloc[1:]
    if not np.isfinite(returns.to_numpy()).all():
        raise DataError("Return calculation produced invalid values.")

    return MonthlyData(prices=prices, returns=returns, assets=assets)
