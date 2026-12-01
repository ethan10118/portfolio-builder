"""Release boundaries: usable presets, explicit caps, and unchanged weights."""

import pytest

from defaults import DEFAULT_CONFIG, DEMO_CONFIG, STARTER_WEIGHTS_BPS, examples
from engine.portfolio import ConfigError, PortfolioConfig, MAX_POSITIONS, MAX_RETURN_CELLS
from engine.providers.demo import DemoProvider


def test_live_starter_has_15_distinct_assets_and_valid_compute_budget():
    config = PortfolioConfig.from_dict(DEFAULT_CONFIG)
    assert config.data_mode == "live"
    assert config.initial_capital == 10_000
    assert len(config.positions) == len(set(config.symbols)) == 15
    assert sum(STARTER_WEIGHTS_BPS.values()) == 10_000
    assert config.paths * config.horizon_months * len(config.positions) <= MAX_RETURN_CELLS
    assert config.paths == 4_000
    assert config.horizon_years == 10
    assert config.weights.sum() == pytest.approx(1)


def test_presets_have_explicit_sources_and_do_not_share_mutable_positions():
    live = examples("live")
    offline = examples("demo")
    assert len(live) == 4 and len(offline) == 3
    for entry in live:
        assert PortfolioConfig.from_dict(entry["config"]).data_mode == "live"
    fixture_symbols = {record["symbol"] for record in DemoProvider().search("")}
    for entry in offline:
        config = PortfolioConfig.from_dict(entry["config"])
        assert config.data_mode == "demo"
        assert set(config.symbols) <= fixture_symbols
    original_weight = DEFAULT_CONFIG["positions"][0]["weight"]
    live[0]["config"]["positions"][0]["weight"] = 0.9
    assert DEFAULT_CONFIG["positions"][0]["weight"] == original_weight
    assert DEMO_CONFIG["data_mode"] == "demo"


@pytest.mark.parametrize("horizon", [1, 5, 10])
def test_new_horizon_boundaries_accept_supported_values(horizon):
    config = PortfolioConfig.from_dict({**DEMO_CONFIG, "horizon_years": horizon})
    assert config.horizon_months == horizon * 12


@pytest.mark.parametrize("horizon", [0, 11, 15, 30])
def test_horizon_cap_is_enforced_by_backend(horizon):
    with pytest.raises(ConfigError, match="Future horizon"):
        PortfolioConfig.from_dict({**DEMO_CONFIG, "horizon_years": horizon})


def test_asset_limit_and_budget_are_separate_constraints():
    positions = [{"symbol": f"TEST{i}", "weight": 1 / MAX_POSITIONS}
                 for i in range(MAX_POSITIONS)]
    valid = {**DEMO_CONFIG, "positions": positions, "paths": 4000}
    assert len(PortfolioConfig.from_dict(valid).positions) == MAX_POSITIONS
    with pytest.raises(ConfigError, match="too large"):
        PortfolioConfig.from_dict({**valid, "paths": 10000})
    too_many = [{"symbol": f"TEST{i}", "weight": 1 / (MAX_POSITIONS + 1)}
                for i in range(MAX_POSITIONS + 1)]
    with pytest.raises(ConfigError, match="positions"):
        PortfolioConfig.from_dict({**valid, "positions": too_many})