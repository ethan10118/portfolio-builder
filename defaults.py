"""Illustrative allocations. None of these presets is a recommendation."""

from copy import deepcopy

DEMO_CONFIG = {
    "name": "Balanced allocation", "data_mode": "demo",
    "positions": [{"symbol": "VTI", "weight": .35}, {"symbol": "VXUS", "weight": .15},
                  {"symbol": "JPM", "weight": .10}, {"symbol": "IEF", "weight": .15},
                  {"symbol": "TIP", "weight": .25}],
    "initial_capital": 10000, "contribution_amount": 250,
    "contribution_frequency": "monthly", "rebalance": "monthly",
    "lookback_years": 10, "horizon_years": 10,
    "model": "block_bootstrap", "paths": 10000, "block_months": 3,
    "seed": 42, "risk_free_rate": None, "end_month": None, "duration_inputs": [],
}


# Starting weights are an illustrative UI preset, not optimized allocations.
# Integer basis points make the displayed weights total exactly 100.00%.
STARTER_WEIGHTS_BPS = {
    "AAPL": 800,
    "MSFT": 800,
    "NVDA": 600,
    "JPM": 800,
    "BAC": 400,
    "JNJ": 700,
    "LLY": 500,
    "AMZN": 700,
    "HD": 500,
    "PG": 600,
    "CAT": 600,
    "XOM": 600,
    "GOOGL": 800,
    "IEF": 800,
    "TIP": 800,
}

DEFAULT_CONFIG = {
    **deepcopy(DEMO_CONFIG),
    "name": "15-asset starter portfolio",
    "data_mode": "live",
    "positions": [{"symbol": symbol, "weight": bps / 10_000}
                  for symbol, bps in STARTER_WEIGHTS_BPS.items()],
    # 4,000 x 120 x 15 stays inside the existing 24-million-cell budget.
    "paths": 4_000,
}


def examples(data_mode="live"):
    """Return named quick-run choices without loading any market data."""
    balanced = deepcopy(DEMO_CONFIG)
    balanced["data_mode"] = data_mode
    stocks = deepcopy(balanced)
    stocks.update(name="Four-stock portfolio", contribution_amount=0,
                  positions=[{"symbol": "AAPL", "weight": .35}, {"symbol": "MSFT", "weight": .30},
                             {"symbol": "GOOGL", "weight": .20}, {"symbol": "JPM", "weight": .15}])
    simple = deepcopy(balanced)
    simple.update(name="Two-fund portfolio", positions=[{"symbol": "VTI", "weight": .60},
                                                       {"symbol": "IEF", "weight": .40}])
    presets = [
        ("balanced", "Balanced", "5 assets", balanced),
        ("equity", "Equity", "4 stocks", stocks),
        ("two-fund", "Two-fund", "2 funds", simple),
    ]
    if data_mode in {"live", "csv"}:
        diversified = deepcopy(DEFAULT_CONFIG)
        diversified["data_mode"] = data_mode
        presets.insert(0, ("diversified", "Diversified", "15 assets", diversified))
    return [
        {"id": preset_id, "title": title, "description": description,
         "name": config["name"], "config": config}
        for preset_id, title, description, config in presets
    ]
