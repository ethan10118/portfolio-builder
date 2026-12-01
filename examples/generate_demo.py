"""Rebuild the bundled synthetic fixture; this script downloads nothing.

The parameters below are arbitrary teaching inputs, not estimates of expected
returns, real histories, current ETF holdings, or a market model calibration.
"""

from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from engine.data import month_end_sessions
from engine.providers.demo import DEMO_END_MONTH, DEMO_WARNING


def generate_demo(directory: Path | None = None):
    directory = directory or Path(__file__).resolve().parents[1] / "data" / "demo"
    directory.mkdir(parents=True, exist_ok=True)
    dates = month_end_sessions(180, DEMO_END_MONTH)
    rng = np.random.default_rng(20261124)
    shocks = rng.normal(size=(180, 3))
    # Deliberate stress periods provide visible downside in the offline UI.
    shocks[51:54, 0] -= np.array([3.2, 2.0, 1.4])
    shocks[120:124, 1] -= 1.8
    names = {
        "VTI": ("US equity fund", "ETF", .0055, [.040, .001, .001], .006),
        "VXUS": ("International equity fund", "ETF", .0038, [.031, .002, .012], .012),
        "JPM": ("Financial stock", "EQUITY", .0050, [.048, -.004, .001], .025),
        "IEF": ("Nominal Treasury fund", "ETF", .0018, [-.003, .019, -.002], .003),
        "TIP": ("Inflation-linked Treasury fund", "ETF", .0021, [.001, .013, .011], .004),
        "AAPL": ("Technology stock A", "EQUITY", .0070, [.054, .001, .002], .029),
        "MSFT": ("Technology stock B", "EQUITY", .0067, [.050, .001, .002], .023),
        "GOOGL": ("Communications stock", "EQUITY", .0060, [.052, .002, .002], .027),
        "SPY": ("Large-cap equity fund", "ETF", .0054, [.039, .001, .001], .005),
    }
    stocks = {"AAPL": "Technology", "MSFT": "Technology", "GOOGL": "Communication Services", "JPM": "Financial Services"}
    sector_mix = {
        "Technology": .28, "Financial Services": .15, "Healthcare": .12,
        "Industrials": .12, "Consumer Cyclical": .10,
        "Communication Services": .08, "Other equity sectors": .15,
    }
    assets = {}
    retrieved_at = "2026-11-24T00:00:00+00:00"
    for symbol, (label, kind, drift, loading, noise) in names.items():
        log_returns = drift + shocks @ np.array(loading) + rng.normal(0, noise, 180)
        values = 100 * np.exp(np.r_[0., np.cumsum(log_returns)])
        pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "adjusted_close": values}).to_csv(
            directory / f"{symbol}.csv", index=False, float_format="%.10f",
        )
        is_bond = symbol in {"IEF", "TIP"}
        meta = {
            "symbol": symbol, "name": f"Synthetic demo: {label} ({symbol})",
            "currency": "USD", "instrument_type": kind,
            "exchange": "NYSE_ARCA" if kind == "ETF" else "NASDAQ",
            "source": "Synthetic teaching fixture — NOT market data",
            "synthetic": True,
            "retrieved_at": retrieved_at, "adjustment": "total_return_adjusted",
            "asset_class": "nominal_treasury" if symbol == "IEF" else "tips" if symbol == "TIP" else "equity",
            "equity_fraction": 0.0 if is_bond else 1.0,
            "sector": stocks.get(symbol), "sector_basis": "equity" if not is_bond else "unknown",
            "sector_weights": {}, "holdings": [], "as_of": dates[-1].strftime("%Y-%m-%d"),
            "warnings": [DEMO_WARNING],
        }
        if symbol in {"VTI", "SPY"}:
            meta["sector_weights"] = sector_mix
            meta["holdings"] = [
                {"symbol": s, "name": f"Synthetic demo holding {s}", "weight": w, "sector": stocks[s]}
                for s, w in [("AAPL", .07), ("MSFT", .06), ("GOOGL", .04), ("JPM", .02)]
            ]
        elif symbol == "VXUS":
            meta["sector_weights"] = {
                "Financial Services": .25, "Industrials": .18, "Technology": .15,
                "Consumer Cyclical": .12, "Healthcare": .10, "Other equity sectors": .20,
            }
            meta["holdings"] = [
                {"symbol": "TSM", "name": "Synthetic demo holding TSM", "weight": .03, "sector": "Technology"},
                {"symbol": "ASML", "name": "Synthetic demo holding ASML", "weight": .018, "sector": "Technology"},
            ]
        assets[symbol] = meta
    (directory / "assets.json").write_text(
        json.dumps({"schema_version": 1, "notice": DEMO_WARNING, "assets": assets}, indent=2) + "\n",
        encoding="utf-8",
    )
    return directory


if __name__ == "__main__":
    print(f"Synthetic fixture written to {generate_demo()}")