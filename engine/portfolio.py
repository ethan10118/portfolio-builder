"""Validated, immutable settings shared by the UI and financial engine.

Weights and rates are fractions: 0.35 means 35%, and 0.03 means 3%.
This module has no Flask or market-data dependencies.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
import math
import re

import numpy as np


MAX_RETURN_CELLS = 24_000_000
MAX_POSITIONS = 40
MAX_HORIZON_YEARS = 10


class ConfigError(ValueError):
    """The requested portfolio settings are invalid."""


def finite_number(value, label, minimum=None, maximum=None, strict_min=False):
    """Validate JSON numbers without accepting booleans or numeric strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{label} must be a number.")
    try:
        number = float(value)
    except (ValueError, OverflowError) as exc:
        raise ConfigError(f"{label} is outside the supported numeric range.") from exc
    if not math.isfinite(number):
        raise ConfigError(f"{label} must be finite.")
    if minimum is not None and (number <= minimum if strict_min else number < minimum):
        comparison = "greater than" if strict_min else "at least"
        raise ConfigError(f"{label} must be {comparison} {minimum:g}.")
    if maximum is not None and number > maximum:
        raise ConfigError(f"{label} must be at most {maximum:g}.")
    return number


def whole_number(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ConfigError(f"{label} must be an integer from {minimum} to {maximum}.")
    return value


def choice(value, label, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise ConfigError(f"{label} must be one of: {', '.join(allowed)}.")
    return value


@dataclass(frozen=True)
class Position:
    symbol: str
    weight: float


@dataclass(frozen=True)
class PortfolioConfig:
    positions: tuple[Position, ...]
    name: str = "My portfolio"
    initial_capital: float = 10_000.0
    contribution_amount: float = 0.0
    contribution_frequency: str = "monthly"
    rebalance: str = "monthly"
    lookback_years: int = 10
    horizon_years: int = 10
    model: str = "block_bootstrap"
    paths: int = 10_000
    block_months: int = 3
    seed: int = 42
    risk_free_rate: float | None = None
    data_mode: str = "demo"
    end_month: str | None = None

    @classmethod
    def from_dict(cls, payload):
        """Parse a request. Unrelated application fields are intentionally ignored."""
        if not isinstance(payload, dict):
            raise ConfigError("Portfolio settings must be a JSON object.")
        raw_positions = payload.get("positions")
        if not isinstance(raw_positions, list) or not 1 <= len(raw_positions) <= MAX_POSITIONS:
            raise ConfigError(f"Choose between 1 and {MAX_POSITIONS} positions.")

        positions = []
        symbols = set()
        for raw in raw_positions:
            if not isinstance(raw, dict):
                raise ConfigError("Each position must contain a symbol and weight.")
            symbol = raw.get("symbol")
            if not isinstance(symbol, str):
                raise ConfigError("Every ticker must be text.")
            symbol = symbol.strip().upper()
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol):
                raise ConfigError(f"Invalid ticker: {symbol!r}.")
            if symbol in symbols:
                raise ConfigError(f"Duplicate ticker: {symbol}.")
            symbols.add(symbol)
            weight = finite_number(raw.get("weight"), f"{symbol} weight", 0, 1, True)
            positions.append(Position(symbol, weight))
        total = math.fsum(position.weight for position in positions)
        if not math.isclose(total, 1.0, rel_tol=0, abs_tol=1e-8):
            raise ConfigError(f"Weights must total 100%; current total is {total * 100:g}%.")
        # Remove only floating-point roundoff after checking the actual total.
        positions = tuple(Position(p.symbol, p.weight / total) for p in positions)

        name = payload.get("name", "My portfolio")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
            raise ConfigError("Portfolio name must contain 1 to 60 characters.")
        initial = finite_number(payload.get("initial_capital", 10_000),
                                "Initial capital", 0, 1_000_000_000, True)
        contribution = finite_number(payload.get("contribution_amount", 0),
                                     "Contribution amount", 0, 10_000_000)
        contribution_frequency = choice(payload.get("contribution_frequency", "monthly"),
                                        "Contribution frequency", ("monthly", "quarterly", "annual"))
        rebalance = choice(payload.get("rebalance", "monthly"), "Rebalancing",
                           ("monthly", "quarterly", "annual", "none"))
        lookback = whole_number(payload.get("lookback_years", 10), "Lookback", 5, 15)
        if lookback not in (5, 10, 15):
            raise ConfigError("Lookback must be 5, 10 or 15 years.")
        horizon = whole_number(payload.get("horizon_years", 10), "Future horizon", 1, MAX_HORIZON_YEARS)
        # A model can be registered without changing accounting or chart code.
        from engine.models import MODEL_REGISTRY
        model = choice(payload.get("model", "block_bootstrap"), "Model", tuple(MODEL_REGISTRY))
        paths = whole_number(payload.get("paths", 10_000), "Simulation paths", 200, 10_000)
        block = whole_number(payload.get("block_months", 3), "Block length", 1, 24)
        seed = whole_number(payload.get("seed", 42), "Random seed", 0, 2**32 - 1)
        risk_free = payload.get("risk_free_rate")
        if risk_free is not None:
            risk_free = finite_number(risk_free, "Annual effective risk-free assumption", -1, 1, True)
        mode = choice(payload.get("data_mode", "demo"), "Data source", ("demo", "live", "csv"))
        end_month = payload.get("end_month")
        if end_month is not None:
            if not isinstance(end_month, str) or not re.fullmatch(r"\d{4}-\d{2}", end_month):
                raise ConfigError("End month must use YYYY-MM, or be null for the default.")
            try:
                datetime.strptime(end_month, "%Y-%m")
            except ValueError as exc:
                raise ConfigError("End month is not a valid calendar month.") from exc
        if paths * horizon * 12 * len(positions) > MAX_RETURN_CELLS:
            allowed_paths = MAX_RETURN_CELLS // (horizon * 12 * len(positions))
            raise ConfigError(
                f"This simulation is too large. With {len(positions)} positions and a "
                f"{horizon}-year horizon, choose at most {allowed_paths:,} paths, "
                "or reduce the horizon or number of positions."
            )

        return cls(positions, name.strip(), initial, contribution, contribution_frequency,
                   rebalance, lookback, horizon, model, paths, block, seed, risk_free, mode, end_month)

    @property
    def symbols(self):
        return [position.symbol for position in self.positions]

    @property
    def weights(self):
        return np.array([position.weight for position in self.positions], dtype=float)

    @property
    def history_months(self):
        return self.lookback_years * 12

    @property
    def horizon_months(self):
        return self.horizon_years * 12

    def to_dict(self):
        result = asdict(self)
        result["positions"] = [asdict(position) for position in self.positions]
        return result
