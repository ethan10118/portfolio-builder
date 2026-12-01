"""Portfolio requests are a boundary: invalid inputs fail before network work."""

import pytest

from engine.portfolio import ConfigError, PortfolioConfig


def request(**changes):
    payload = {"positions": [{"symbol": "AAA", "weight": 0.6}, {"symbol": "BBB", "weight": 0.4}]}
    payload.update(changes)
    return payload


def test_defaults_and_roundtrip():
    config = PortfolioConfig.from_dict(request())
    assert config.symbols == ["AAA", "BBB"]
    assert config.weights.tolist() == [0.6, 0.4]
    assert config.history_months == config.horizon_months == 120
    assert config.paths == 10_000
    assert config.risk_free_rate is None
    assert PortfolioConfig.from_dict(config.to_dict()) == config


@pytest.mark.parametrize("changes", [
    {"positions": []},
    {"positions": [{"symbol": "AAA", "weight": 0.7}]},
    {"positions": [{"symbol": "AAA", "weight": 1}, {"symbol": "aaa", "weight": 0.1}]},
    {"positions": [{"symbol": "^GSPC", "weight": 1}]},
    {"positions": [{"symbol": "AAA", "weight": 1}, {"symbol": "BBB", "weight": 0}]},
    {"positions": [{"symbol": "AAA", "weight": True}]},
    {"initial_capital": 0},
    {"initial_capital": float("inf")},
    {"initial_capital": "10000"},
    {"initial_capital": True},
    {"contribution_amount": -1},
    {"contribution_amount": float("nan")},
    {"contribution_frequency": "weekly"},
    {"rebalance": "daily"},
    {"lookback_years": 6},
    {"lookback_years": 5.0},
    {"horizon_years": 0},
    {"horizon_years": 11},
    {"paths": 0},
    {"paths": 200.0},
    {"seed": True},
    {"seed": -1},
    {"block_months": 25},
    {"risk_free_rate": -1},
    {"risk_free_rate": float("nan")},
    {"risk_free_rate": True},
    {"model": "invented"},
    {"data_mode": "whatever"},
    {"end_month": "2024-13"},
    {"end_month": "2024-1"},
    {"end_month": 202401},
    {"name": " "},
])
def test_invalid_requests_rejected(changes):
    with pytest.raises(ConfigError):
        PortfolioConfig.from_dict(request(**changes))


def test_memory_budget_prevents_oversized_simulation():
    positions = [{"symbol": f"A{i}", "weight": 1 / 40} for i in range(40)]
    with pytest.raises(ConfigError, match="too large"):
        PortfolioConfig.from_dict(request(positions=positions, paths=10_000, horizon_years=10))


def test_normalizes_symbols_but_never_materially_changes_weights():
    config = PortfolioConfig.from_dict(request(positions=[{"symbol": " aapl ", "weight": 1}]))
    assert config.symbols == ["AAPL"]
    with pytest.raises(ConfigError, match="100%"):
        PortfolioConfig.from_dict(request(positions=[{"symbol": "AAPL", "weight": 0.999}]))


def test_negative_effective_rate_is_allowed_and_app_fields_ignored():
    config = PortfolioConfig.from_dict(request(risk_free_rate=-0.01, duration_inputs=[]))
    assert config.risk_free_rate == -0.01


@pytest.mark.parametrize("payload", [None, [], "not a request"])
def test_non_objects_fail(payload):
    with pytest.raises(ConfigError):
        PortfolioConfig.from_dict(payload)
