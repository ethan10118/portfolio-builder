"""Connect providers and pure calculations into a reproducible result bundle."""

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

import numpy as np
import pandas as pd

from engine.cashflows import run_ledger
from engine.data import DataError, UnsupportedAssetError, load_monthly_data, provider_map
from engine.exposure import build_exposure
from engine.fixed_income import rate_scenarios, validate_duration_inputs
from engine.metrics import drawdown_series, growth_index, historical_metrics
from engine.portfolio import PortfolioConfig
from engine.risk_free import resolve_risk_free
from engine.simulation import simulate


ASSUMPTIONS = [
    "USD; fractional holdings; no taxes, transaction costs or withdrawals.",
    "Adjusted-price ratios are a provider-based total-return proxy; distributions are not added again.",
    "Each month: apply returns, add any end-of-period deposit at target weights, then rebalance if due.",
    "Quarterly and annual events occur every 3 or 12 elapsed months from inception.",
    "Historical statistics use time-weighted returns. Deposits are not counted as investment gains.",
    "Individual-asset statistics use each selected security's own adjusted-price returns over the same aligned dates; ETF constituents are not separate backtests.",
    "Historical lines are rebased to 100 at the last observed month. Future wealth includes deposits and starts from your initial capital.",
    "Future scenarios start at the last completed historical month, not an intraday price or necessarily today's date.",
    "All future values are nominal USD. There is no assumed inflation path.",
    "The bootstrap resamples joint historical blocks. Percentiles are model-conditioned scenarios, not guaranteed best or worst outcomes.",
    "A sequence of marginal medians need not be any single simulated investment path.",
    "Historical selection, survivorship and changing markets can make this sample unrepresentative of the future.",
    "Current ETF snapshots do not reconstruct the fund's historical constituents.",
]


def validate_payload(payload):
    config = PortfolioConfig.from_dict(payload)
    durations = validate_duration_inputs(payload.get("duration_inputs", []), config.symbols)
    return config, durations


def canonical_payload(payload):
    config, durations = validate_payload(payload)
    return {**config.to_dict(), "duration_inputs": durations}


def _json_safe(value):
    """Convert arrays and dates. Null represents undefined correlations/stats."""
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, (np.floating, float)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (datetime, pd.Timestamp)):
        return value.isoformat()
    return value


class AnalysisService:
    def __init__(self, provider_for_mode, demo_end_month="2026-10", risk_free_provider=None):
        self.provider_for_mode = provider_for_mode
        self.demo_end_month = demo_end_month
        self.risk_free_provider = risk_free_provider

    def analyze(self, payload):
        config, durations = validate_payload(payload)
        provider = self.provider_for_mode(config.data_mode)
        end_month = config.end_month
        if config.data_mode == "demo" and end_month is None:
            end_month = self.demo_end_month
        data = load_monthly_data(config.symbols, config.history_months, provider, end_month)
        synthetic = config.data_mode == "demo" or any(info.synthetic for info in data.assets.values())
        values = data.returns.to_numpy()
        ledger = run_ledger(values, config)
        growth = growth_index(ledger.period_returns)
        benchmark = resolve_risk_free(data.prices.index, config.risk_free_rate,
                                      provider=self.risk_free_provider, synthetic=synthetic)
        metric_arguments = ({"annual_risk_free_rate": config.risk_free_rate}
                            if config.risk_free_rate is not None else
                            {"risk_free_returns": benchmark.returns})
        metrics = historical_metrics(ledger.period_returns, **metric_arguments)
        asset_metrics = {
            symbol: {"name": data.assets[symbol].name,
                     **historical_metrics(data.returns[symbol].to_numpy(), **metric_arguments)}
            for symbol in config.symbols
        }
        projection = simulate(values, config).to_dict()
        periods = pd.period_range(data.as_of.to_period("M"), periods=config.horizon_months + 1, freq="M")
        projection["dates"] = [data.as_of.date().isoformat()] + [p.end_time.date().isoformat() for p in periods[1:]]
        def fetch_profile(symbol):
            try:
                profile = provider.profile(symbol)
                if not isinstance(profile, dict):
                    raise DataError("Invalid profile response; price analysis remains available.")
            except UnsupportedAssetError:
                raise
            except DataError as exc:
                return {}, f"{symbol}: exposure metadata unavailable. {exc}"
            return profile, None

        warnings, profiles = [], {}
        fetched_profiles = provider_map(provider, fetch_profile, config.symbols)
        for symbol, (profile, warning) in zip(config.symbols, fetched_profiles):
            if warning:
                warnings.append(warning)
            profiles[symbol] = {**asdict(data.assets[symbol]), "asset_class": "unknown", **profile}
        exposure = build_exposure(config.positions, profiles)
        rates = rate_scenarios(config, profiles, durations)
        if synthetic:
            warnings.insert(0, "SYNTHETIC DEMO: prices, returns and exposure snapshots are generated fixtures, not market history. Use Live Yahoo or your own verified CSV data for market analysis.")
        warnings.extend(benchmark.metadata["warnings"])
        warnings.append("Maximum drawdown is sampled monthly; intra-month losses can be larger.")
        warnings.extend(exposure["warnings"])
        snapshot = {"symbols": config.symbols, "dates": data.returns.index.strftime("%Y-%m-%d").tolist(),
                    "returns": values.tolist()}
        fingerprint = hashlib.sha256(json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        history = {
            "dates": data.prices.index.strftime("%Y-%m-%d").tolist(),
            "asset_indices": {s: (100 * data.prices[s] / data.prices[s].iloc[-1]).tolist() for s in config.symbols},
            "portfolio_index": (100 * growth / growth[-1]).tolist(),
            "wealth": ledger.wealth.tolist(), "contributed": ledger.contributed.tolist(),
            "monthly_returns": ledger.period_returns.tolist(),
            "drawdown": drawdown_series(ledger.period_returns).tolist(),
            "metrics": metrics, "asset_metrics": asset_metrics,
            "risk_free": benchmark.metadata, "ending_wealth": float(ledger.wealth[-1]),
            "net_gain": float(ledger.wealth[-1] - ledger.contributed[-1]),
            "correlation": {"symbols": config.symbols, "matrix": data.returns.corr().to_numpy()},
        }
        return _json_safe({
            "schema_version": "1.0", "run_id": str(uuid4()),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "config": {**config.to_dict(), "duration_inputs": durations},
            "as_of": data.as_of.date().isoformat(), "synthetic": synthetic,
            "history": history, "projection": projection, "exposure": exposure, "rates": rates,
            "provenance": [asdict(data.assets[s]) for s in config.symbols],
            "warnings": list(dict.fromkeys(warnings)), "assumptions": ASSUMPTIONS,
            "input_snapshot": {**snapshot, "sha256": fingerprint},
        })
