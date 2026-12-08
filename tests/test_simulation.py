"""Joint resampling, model interchangeability and distribution accounting."""

import json

import numpy as np
import pytest

from engine.models import MODEL_REGISTRY
from engine.models.base import ReturnPaths
from engine.models.block_bootstrap import JointBlockBootstrap
from engine.portfolio import PortfolioConfig
from engine.simulation import probability_mass, simulate


def settings(**changes):
    payload = {"positions": [{"symbol": "AAA", "weight": 0.6}, {"symbol": "BBB", "weight": 0.4}],
               "horizon_years": 1, "paths": 200}
    payload.update(changes)
    return PortfolioConfig.from_dict(payload)


def history():
    first = np.arange(1, 61) / 1000
    return np.column_stack([first, -first / 2])


@pytest.mark.parametrize("block_months", [1, 3, 6, 12])
def test_joint_sampling_preserves_asset_relationship_and_block_order(block_months):
    # 29 months also exercises a partial final block for every length above 1.
    sampled = JointBlockBootstrap(block_months).sample(history(), 29, 40, 42)
    paths = sampled.returns
    assert paths.shape == (40, 29, 2)
    assert sampled.metadata["block_months"] == block_months
    np.testing.assert_allclose(paths[:, :, 1], -paths[:, :, 0] / 2)
    for start in range(0, 29, block_months):
        np.testing.assert_allclose(
            np.diff(paths[:, start:start + block_months, 0], axis=1), 0.001
        )
    assert paths.min() >= history().min()
    assert paths.max() <= history().max()


def test_seed_reproduces_results_without_touching_global_random_state():
    model = JointBlockBootstrap(3)
    np.random.seed(123)
    before = np.random.get_state()
    first = model.sample(history(), 12, 200, 7).returns
    second = model.sample(history(), 12, 200, 7).returns
    other = model.sample(history(), 12, 200, 8).returns
    after = np.random.get_state()
    np.testing.assert_array_equal(first, second)
    assert not np.array_equal(first, other)
    np.testing.assert_array_equal(before[1], after[1])
    assert before[2:] == after[2:]


def test_zero_return_simulation_matches_contribution_ledger():
    result = simulate(np.zeros((60, 2)), settings(contribution_amount=100))
    assert result.wealth.shape == (200, 13)
    np.testing.assert_allclose(result.wealth[:, -1], 11_200)
    assert result.ending["contributed"] == 11_200
    assert result.ending["median_gain"] == pytest.approx(0)
    assert result.ending["loss_probability"] == 0
    for values in result.quantiles.values():
        np.testing.assert_allclose(values, result.contributed)
    assert result.model["historical_months"] == 60


def test_percentile_order_and_initial_anchor():
    result = simulate(history(), settings())
    quantiles = np.array(list(result.quantiles.values()))
    assert (np.diff(quantiles, axis=0) >= 0).all()
    np.testing.assert_allclose(quantiles[:, 0], 10_000)
    np.testing.assert_allclose(result.heatmap["mass"].sum(axis=0), 1)
    assert result.heatmap["underflow"] == result.heatmap["overflow"] == 0
    json.dumps(result.to_dict(), allow_nan=False)


def test_common_bins_include_extreme_tails_and_maximum_endpoint():
    wealth = np.array([[100, 0, 1], [100, 200, 1_000_000], [100, 100, 99]])
    surface = probability_mass(wealth, bins=10)
    assert surface["edges"][0] == 0
    assert surface["edges"][-1] == 1_000_000
    assert surface["mass"][-1, -1] == pytest.approx(1 / 3)
    np.testing.assert_allclose(surface["mass"].sum(axis=0), 1)


def test_constant_wealth_has_valid_nonzero_width_bins():
    surface = probability_mass(np.full((10, 4), 100.0))
    assert (np.diff(surface["edges"]) > 0).all()
    np.testing.assert_allclose(surface["mass"].sum(axis=0), 1)


def test_sampled_loss_probability_uses_total_deposited_capital():
    result = simulate(np.full((60, 2), -0.01), settings(contribution_amount=100))
    assert result.ending["loss_probability"] == 1
    assert result.ending["median_gain"] < 0


def test_model_can_be_substituted_without_changing_the_ledger(monkeypatch):
    class FixedReturnModel:
        def sample(self, history, horizon, paths, seed):
            return ReturnPaths(np.full((paths, horizon, history.shape[1]), 0.01), {"id": "fixed_test"})

    monkeypatch.setitem(MODEL_REGISTRY, "fixed_test", lambda config: FixedReturnModel())
    result = simulate(history(), settings(model="fixed_test", contribution_amount=0))
    assert result.ending["p50"] == pytest.approx(10_000 * 1.01**12)
    assert result.model["id"] == "fixed_test"


def test_short_history_is_rejected_at_simulation_boundary():
    with pytest.raises(ValueError, match="60"):
        simulate(history()[:59], settings())


@pytest.mark.parametrize("args", [
    {"horizon": 0, "paths": 10, "seed": 1},
    {"horizon": 3, "paths": 0, "seed": 1},
    {"horizon": 3, "paths": 10, "seed": True},
    {"horizon": 3, "paths": 10, "seed": -1},
])
def test_bad_sampling_parameters_rejected(args):
    with pytest.raises(ValueError):
        JointBlockBootstrap().sample(history(), **args)


def test_block_longer_than_history_is_rejected():
    with pytest.raises(ValueError):
        JointBlockBootstrap(4).sample(history()[:3], 5, 10, 42)


def test_bad_surface_inputs_rejected():
    with pytest.raises(ValueError):
        probability_mass([[100, float("inf")]])


def test_logarithmic_bins_count_extreme_endpoints_without_losing_probability():
    wealth = np.array([[1.0, 100.0], [10.0, 1_000.0], [100.0, 10_000.0]])
    surface = probability_mass(wealth, bins=4, binning="logarithmic")
    np.testing.assert_allclose(surface["edges"], [1, 10, 100, 1_000, 10_000])
    np.testing.assert_allclose(np.diff(np.log(surface["edges"])), np.log(10))
    np.testing.assert_allclose(surface["centers"], np.sqrt(surface["edges"][:-1] * surface["edges"][1:]))
    np.testing.assert_allclose(surface["mass"][:, 0], [1 / 3, 1 / 3, 1 / 3, 0])
    np.testing.assert_allclose(surface["mass"][:, 1], [0, 0, 1 / 3, 2 / 3])
    np.testing.assert_allclose(surface["mass"].sum(axis=0), 1)
    assert surface["underflow"] == surface["overflow"] == 0
    assert surface["binning"] == "logarithmic"


def test_logarithmic_bins_retain_early_horizon_resolution_with_large_later_values():
    wealth = np.array([[10_000, 9_000, 1_000_000], [10_000, 10_000, 2_000_000],
                      [10_000, 11_000, 3_000_000]], dtype=float)
    linear = probability_mass(wealth)
    logarithmic = probability_mass(wealth, bins=160, binning="logarithmic")
    assert np.count_nonzero(linear["mass"][:, 1]) == 1
    assert np.count_nonzero(logarithmic["mass"][:, 1]) == 3
    np.testing.assert_allclose(logarithmic["mass"].sum(axis=0), 1)


def test_logarithmic_bins_reject_zero_while_legacy_linear_bins_still_accept_it():
    wealth = [[0.0, 100.0]]
    with pytest.raises(ValueError, match="strictly positive"):
        probability_mass(wealth, binning="logarithmic")
    np.testing.assert_allclose(probability_mass(wealth)["mass"].sum(axis=0), 1)
    with pytest.raises(ValueError):
        probability_mass([[100.0, float("nan")]], binning="logarithmic")
    constant = probability_mass(np.full((10, 4), 100.0), bins=160, binning="logarithmic")
    assert np.isfinite(constant["edges"]).all()
    assert (np.diff(constant["edges"]) > 0).all()
    np.testing.assert_allclose(constant["mass"].sum(axis=0), 1)


def test_added_logarithmic_summary_does_not_change_paths_or_percentiles():
    config = settings(contribution_amount=100)
    result = simulate(history(), config)
    from engine.cashflows import run_ledger
    draws = JointBlockBootstrap(config.block_months).sample(
        history(), config.horizon_months, config.paths, config.seed
    )
    original_ledger = run_ledger(draws.returns, config)
    np.testing.assert_array_equal(result.wealth, original_ledger.wealth)
    for key, level in (("p05", 5), ("p25", 25), ("p50", 50), ("p75", 75), ("p95", 95)):
        np.testing.assert_array_equal(result.quantiles[key], np.percentile(original_ledger.wealth, level, axis=0))
    assert result.heatmap["mass"].shape == (60, 13)
    assert result.heatmap_log["mass"].shape == (160, 13)
    assert result.heatmap_log["edges"][0] <= result.wealth.min()
    assert result.heatmap_log["edges"][-1] >= result.wealth.max()
    np.testing.assert_allclose(result.heatmap_log["mass"].sum(axis=0), 1)
    payload = result.to_dict()
    assert len(payload["heatmap_log"]["edges"]) == 161
    assert payload["heatmap_log"]["binning"] == "logarithmic"
    json.dumps(payload, allow_nan=False)
