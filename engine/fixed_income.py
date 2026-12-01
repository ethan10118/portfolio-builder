"""Immediate first-order nominal/real yield scenarios, with explicit inputs."""

from datetime import date
import math
import numpy as np


class DurationError(ValueError):
    """A duration assumption cannot be used for this scenario."""


def validate_duration_inputs(inputs, symbols):
    """No guessed ETF durations: require a value, date, and source per input."""
    if inputs is None:
        return []
    if not isinstance(inputs, list) or len(inputs) > len(symbols):
        raise DurationError("Duration inputs must be a list with at most one entry per position.")
    cleaned, seen = [], set()
    for item in inputs:
        if not isinstance(item, dict):
            raise DurationError("Each duration input must be an object.")
        symbol = item.get("symbol")
        if not isinstance(symbol, str):
            raise DurationError("A duration input needs a ticker.")
        symbol = symbol.strip().upper()
        if symbol not in symbols or symbol in seen:
            raise DurationError("Duration inputs must identify unique assets in this portfolio.")
        seen.add(symbol)
        value = item.get("duration")
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not 0 < value <= 40 or not math.isfinite(value)):
            raise DurationError(f"{symbol}: enter effective or modified duration between 0 and 40 years.")
        yield_type = item.get("yield_type")
        if not isinstance(yield_type, str) or yield_type not in {"nominal", "real"}:
            raise DurationError(f"{symbol}: yield type must be nominal or real.")
        try:
            as_of = date.fromisoformat(item.get("as_of", ""))
        except (TypeError, ValueError) as exc:
            raise DurationError(f"{symbol}: enter the duration observation date as YYYY-MM-DD.") from exc
        if as_of > date.today():
            raise DurationError(f"{symbol}: duration observation cannot be in the future.")
        source = item.get("source")
        if not isinstance(source, str) or not source.strip() or len(source) > 500:
            raise DurationError(f"{symbol}: provide the issuer/source of the duration input (up to 500 characters).")
        cleaned.append({"symbol": symbol, "duration": float(value),
                        "yield_type": yield_type, "as_of": as_of.isoformat(),
                        "source": source.strip()})
    return cleaned


def rate_scenarios(config, profiles, duration_inputs):
    """Change in covered holdings only: -weight * capital * duration * dy.

    These are user-entered assumptions, not verified live issuer data. No
    carry, inflation accrual, reinvestment, convexity, or time path is inferred.
    """
    inputs = validate_duration_inputs(duration_inputs, config.symbols)
    weights = dict(zip(config.symbols, config.weights))
    shocks = np.array([-100, -75, -50, -25, 0, 25, 50, 75, 100])
    rows, warnings = [], []
    for item in inputs:
        symbol = item["symbol"]
        profile = profiles.get(symbol, {})
        asset_class = profile.get("asset_class", "unknown")
        if asset_class not in {"nominal_treasury", "tips", "bond"}:
            warnings.append(f"{symbol}: omitted from rate scenarios because fixed-income classification is unverified.")
            continue
        expected = "real" if asset_class == "tips" else "nominal"
        if item["yield_type"] != expected:
            raise DurationError(f"{symbol}: use a {expected} yield shock for this asset class.")
        if (date.today() - date.fromisoformat(item["as_of"])).days > 90:
            warnings.append(f"{symbol}: supplied duration is over 90 days old; the scenario may not describe its current sensitivity.")
        changes = -item["duration"] * shocks / 10_000
        rows.append({**item, "weight": float(weights[symbol]), "changes": changes.tolist(),
                     "dollar_changes": (changes * weights[symbol] * config.initial_capital).tolist()})
    covered = sum(r["weight"] for r in rows)
    surface = np.zeros((len(shocks), len(shocks)))
    for row in rows:
        delta_y = shocks[None, :] if row["yield_type"] == "nominal" else shocks[:, None]
        surface += -config.initial_capital * row["weight"] * row["duration"] * delta_y / 10_000
    if not rows:
        warnings.append("Supply an issuer-sourced duration, observation date and nominal/real yield type to enable this panel.")
    return {
        "available": bool(rows), "coverage": covered,
        "shocks_bps": shocks.tolist(), "rows": rows,
        "surface": {"nominal_bps": shocks.tolist(), "real_bps": shocks.tolist(),
                    "values": surface.tolist()},
        "warnings": warnings,
        "assumption": "User-entered duration; first-order, immediate parallel rate shock on covered holdings only.",
        "excluded": "Other assets are unmodeled, not assumed immune. No income, inflation accrual, convexity or credit-spread scenario.",
    }