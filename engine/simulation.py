"""Model orchestration and distribution summaries in nominal dollars."""

from dataclasses import dataclass

import numpy as np

from engine.cashflows import run_ledger, validate_returns
from engine.models import MODEL_REGISTRY
from engine.portfolio import PortfolioConfig


PERCENTILES = {"p05": 5, "p25": 25, "p50": 50, "p75": 75, "p95": 95}


def probability_mass(wealth, bins=60, binning="linear"):
    """Common value bins across all dates; each date's mass sums to one.

    Every finite path is included, including the maximum in the final bin.
    Linear bins have equal dollar width. Logarithmic bins have equal log-value
    width and unequal dollar widths, which resolves proportional changes over
    long horizons. In either case the output is probability *per bin*, not a
    probability density per dollar. No paths are discarded or smoothed.
    """
    values = np.asarray(wealth, dtype=float)
    if values.ndim != 2 or any(size == 0 for size in values.shape):
        raise ValueError("The surface requires paths × dates wealth.")
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Wealth paths must be finite and nonnegative.")
    if type(bins) is not int or not 2 <= bins <= 200:
        raise ValueError("The number of value bins must be between 2 and 200.")
    if binning not in ("linear", "logarithmic"):
        raise ValueError("Value binning must be linear or logarithmic.")
    low, high = float(values.min()), float(values.max())
    if binning == "logarithmic" and low <= 0:
        raise ValueError("Logarithmic value bins require strictly positive wealth.")
    if low == high:
        if binning == "logarithmic":
            low, high = low / 1.01, high * 1.01
        else:
            padding = max(abs(low) * 0.01, 1.0)
            low, high = max(0.0, low - padding), high + padding
    if binning == "logarithmic":
        edges = np.geomspace(low, high, bins + 1)
        # Preserve observed endpoints exactly despite log/exp roundoff.
        edges[0], edges[-1] = low, high
        centers = np.exp((np.log(edges[:-1]) + np.log(edges[1:])) / 2)
    else:
        edges = np.linspace(low, high, bins + 1)
        centers = edges[:-1] + np.diff(edges) / 2
    if not np.isfinite(edges).all() or not (np.diff(edges) > 0).all():
        raise ValueError("Value-bin boundaries exceeded the supported numerical range.")
    mass = np.empty((bins, values.shape[1]), dtype=float)
    for date in range(values.shape[1]):
        counts, _ = np.histogram(values[:, date], bins=edges)
        mass[:, date] = counts / values.shape[0]
    return {
        "edges": edges,
        "centers": centers,
        "mass": mass,
        "underflow": 0,
        "overflow": 0,
        "binning": binning,
        "units": ("Probability mass per common logarithmic USD value bin at each date"
                  if binning == "logarithmic" else "Probability mass per common USD value bin at each date"),
    }


@dataclass(frozen=True)
class SimulationResult:
    wealth: np.ndarray
    quantiles: dict[str, np.ndarray]
    contributed: np.ndarray
    heatmap: dict
    ending: dict
    model: dict
    heatmap_log: dict | None = None

    def to_dict(self):
        """JSON-safe chart summaries; do not transmit all individual paths."""
        return {
            "quantiles": {key: value.tolist() for key, value in self.quantiles.items()},
            "contributed": self.contributed.tolist(),
            "heatmap": {key: value.tolist() if isinstance(value, np.ndarray) else value
                        for key, value in self.heatmap.items()},
            "heatmap_log": None if self.heatmap_log is None else {
                key: value.tolist() if isinstance(value, np.ndarray) else value
                for key, value in self.heatmap_log.items()
            },
            "ending": self.ending,
            "model": self.model,
        }


def simulate(history, config: PortfolioConfig, bins=60):
    """Generate joint return paths, run the shared ledger and summarize wealth."""
    history = validate_returns(history)
    if history.ndim != 2 or history.shape[0] < 60:
        raise ValueError("Simulation requires at least 60 aligned monthly returns.")
    if history.shape[1] != len(config.positions):
        raise ValueError("Historical return columns must match the configured positions.")
    if config.model not in MODEL_REGISTRY:
        raise ValueError("The requested return model is not registered.")
    model = MODEL_REGISTRY[config.model](config)
    generated = model.sample(history, config.horizon_months, config.paths, config.seed)
    expected_shape = (config.paths, config.horizon_months, len(config.positions))
    if generated.returns.shape != expected_shape:
        raise ValueError("Return model output does not match the requested path shape.")
    ledger = run_ledger(generated.returns, config)
    quantile_values = np.percentile(ledger.wealth, list(PERCENTILES.values()), axis=0)
    quantiles = dict(zip(PERCENTILES, quantile_values))
    contributed = float(ledger.contributed[-1])
    ending = {key: float(values[-1]) for key, values in quantiles.items()}
    ending.update({
        "contributed": contributed,
        "recurring_contributions": contributed - config.initial_capital,
        "median_gain": float(quantiles["p50"][-1] - contributed),
        "loss_probability": float(np.mean(ledger.wealth[:, -1] < contributed)),
        "loss_definition": "Final nominal wealth below initial capital plus all deposits",
    })
    return SimulationResult(ledger.wealth, quantiles, ledger.contributed,
                            probability_mass(ledger.wealth, bins), ending, generated.metadata,
                            probability_mass(ledger.wealth, 160, binning="logarithmic"))
