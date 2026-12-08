"""Quick-run metadata stays source-aware, offline, and within the host budget."""

from copy import deepcopy
from datetime import datetime, timezone
import json

import numpy as np
import pandas as pd
import pytest

from app import ROOT, create_app
from defaults import DEFAULT_CONFIG, DEMO_CONFIG, examples
from engine.data import AssetHistory, AssetInfo, month_end_sessions
from engine.service import validate_payload


class UnexpectedRead:
    """Bootstrap must never ask any configured provider for market data."""

    def fetch(self, *args, **kwargs):
        pytest.fail("Bootstrap fetched prices")

    def search(self, *args, **kwargs):
        pytest.fail("Bootstrap searched a data provider")

    def profile(self, *args, **kwargs):
        pytest.fail("Bootstrap fetched an asset profile")

    def series(self, *args, **kwargs):
        pytest.fail("Bootstrap fetched Treasury rates")

    context = rate_history = series


def bootstrap(tmp_path, **changes):
    settings = {
        "TESTING": True, "APP_ENV": "development", "SECRET_KEY": "quick-preset-test",
        "DATABASE": str(tmp_path / "test.sqlite3"),
        "CSV_DIRECTORY": str(tmp_path / "missing-csv"),
        "LIVE_DATA_ENABLED": True, "FRED_ENABLED": True,
        "FRED_PROVIDER": UnexpectedRead(),
        "PROVIDERS": {"live": UnexpectedRead(), "demo": UnexpectedRead()},
        "MAX_SIMULATION_CELLS": 24_000_000,
    }
    settings.update(changes)
    app = create_app(settings)
    response = app.test_client().get("/api/bootstrap")
    assert response.status_code == 200
    return app, response.get_json()


def write_manifest(tmp_path, symbols):
    document = json.loads((ROOT / "data" / "demo" / "assets.json").read_text())
    template = document["assets"]["AAPL"]
    document["assets"] = {
        symbol: {**deepcopy(template), "symbol": symbol, "name": f"Fixture {symbol}"}
        for symbol in symbols
    }
    directory = tmp_path / "csv"
    directory.mkdir()
    (directory / "assets.json").write_text(json.dumps(document))
    # No CSV files are written: bootstrap reads the manifest, not prices.
    return str(directory)


def test_live_and_demo_presets_keep_existing_allocations_and_stable_ids(tmp_path):
    originals = deepcopy((DEFAULT_CONFIG, DEMO_CONFIG))
    _, boot = bootstrap(tmp_path)
    modes = boot["examples_by_mode"]
    assert set(modes) == {"live", "demo"}
    assert [item["id"] for item in modes["live"]] == ["diversified", "balanced", "equity", "two-fund"]
    assert [item["id"] for item in modes["demo"]] == ["balanced", "equity", "two-fund"]
    assert modes["live"][0]["config"] == DEFAULT_CONFIG
    assert modes["demo"][0]["config"] == DEMO_CONFIG
    assert boot["examples"] == modes["live"]
    for mode, choices in modes.items():
        for item in choices:
            assert item["title"] and item["description"]
            assert item["name"] == item["config"]["name"]
            assert item["config"]["data_mode"] == mode
            validate_payload(item["config"])
    assert (DEFAULT_CONFIG, DEMO_CONFIG) == originals


def test_disabled_live_source_is_not_exposed_through_quick_presets(tmp_path):
    _, boot = bootstrap(tmp_path, LIVE_DATA_ENABLED=False, FRED_ENABLED=False)
    assert set(boot["examples_by_mode"]) == {"demo"}
    assert boot["examples"] == boot["examples_by_mode"]["demo"]
    assert all(item["id"] != "diversified" for item in boot["examples"])


@pytest.mark.parametrize("budget", [960_000, 12_000_000, 24_000_000])
def test_every_source_preset_is_fitted_to_the_host_budget(tmp_path, budget):
    directory = write_manifest(tmp_path, [p["symbol"] for p in DEFAULT_CONFIG["positions"]] + ["VTI", "VXUS"])
    _, boot = bootstrap(tmp_path, MAX_SIMULATION_CELLS=budget, CSV_DIRECTORY=directory)
    originals = {mode: examples(mode) for mode in boot["examples_by_mode"]}
    for mode, choices in boot["examples_by_mode"].items():
        for item, original in zip(choices, originals[mode], strict=True):
            parsed, _ = validate_payload(item["config"])
            assert parsed.paths * parsed.horizon_months * len(parsed.positions) <= budget
            assert item["config"]["positions"] == original["config"]["positions"]
            assert item["config"]["paths"] <= original["config"]["paths"]


@pytest.mark.parametrize("symbols, expected", [
    (["VTI", "IEF"], ["two-fund"]),
    (["AAPL", "MSFT", "GOOGL", "JPM"], ["equity"]),
    (["VTI", "VXUS", "JPM", "IEF", "TIP"], ["balanced", "two-fund"]),
    (["AAPL"], []),
])
def test_csv_quick_runs_require_every_constituent_in_the_manifest(tmp_path, symbols, expected):
    directory = write_manifest(tmp_path, symbols)
    _, boot = bootstrap(tmp_path, CSV_DIRECTORY=directory)
    assert boot["csv_enabled"] is True
    choices = boot["examples_by_mode"]["csv"]
    assert [item["id"] for item in choices] == expected
    assert all(item["config"]["data_mode"] == "csv" for item in choices)


def test_custom_csv_provider_without_local_metadata_has_no_assumed_presets(tmp_path):
    _, boot = bootstrap(tmp_path, PROVIDERS={"csv": UnexpectedRead()})
    assert boot["csv_enabled"] is True
    assert boot["examples_by_mode"]["csv"] == []


class PresetHistory:
    """Distinct deterministic histories for every preset symbol, never Yahoo."""

    def __init__(self):
        self.dates = month_end_sessions(120, "2026-10")
        self.symbols = list(dict.fromkeys(
            position["symbol"] for item in examples("live")
            for position in item["config"]["positions"]
        ))
        months = np.arange(120, dtype=float)[:, None]
        columns = np.arange(len(self.symbols), dtype=float)[None, :]
        self.returns = .004 + .02 * np.sin(months / 3 + columns / 4) + columns * .0001
        self.prices = 100 * np.vstack([
            np.ones(len(self.symbols)), np.cumprod(1 + self.returns, axis=0),
        ])
        self.fetched = []
        self.profiled = []

    def fetch(self, symbol, start, end):
        self.fetched.append(symbol)
        column = self.symbols.index(symbol)
        return AssetHistory(
            AssetInfo(symbol, f"Synthetic preset fixture {symbol}", "USD", "EQUITY", "NASDAQ",
                      "Synthetic HTTP test fixture", datetime(2026, 11, 1, tzinfo=timezone.utc),
                      synthetic=True),
            pd.Series(self.prices[:, column], index=self.dates, name=symbol),
        )

    def profile(self, symbol):
        self.profiled.append(symbol)
        return {"symbol": symbol, "name": f"Synthetic preset fixture {symbol}",
                "instrument_type": "EQUITY", "asset_class": "equity", "equity_fraction": 1,
                "sector": "Synthetic test sector", "holdings": [], "warnings": []}


@pytest.mark.parametrize("preset_id, block_months", [
    ("diversified", 1), ("balanced", 3), ("equity", 6), ("two-fund", 12),
])
def test_quick_preset_http_analysis_returns_every_selected_asset_and_block_length(tmp_path, preset_id, block_months):
    source = PresetHistory()
    app, _ = bootstrap(tmp_path, PROVIDERS={"live": source})
    client = app.test_client()
    boot = client.get("/api/bootstrap").get_json()
    assert source.fetched == source.profiled == []
    preset = next(item for item in boot["examples_by_mode"]["live"] if item["id"] == preset_id)
    config = deepcopy(preset["config"])
    config.update(paths=200, horizon_years=1, end_month="2026-10", block_months=block_months)
    response = client.post("/api/analyze", json=config, headers={"X-CSRF-Token": boot["csrf_token"]})
    assert response.status_code == 200, response.get_json()
    result = response.get_json()
    selected = [position["symbol"] for position in config["positions"]]
    assert source.fetched == source.profiled == selected
    assert [position["symbol"] for position in result["config"]["positions"]] == selected
    assert result["input_snapshot"]["symbols"] == selected
    assert result["history"]["correlation"]["symbols"] == selected
    assert set(result["history"]["asset_indices"]) == set(selected)
    assert set(result["history"]["asset_metrics"]) == set(selected)
    assert [asset["symbol"] for asset in result["provenance"]] == selected
    assert result["config"]["block_months"] == block_months
    assert result["projection"]["model"]["block_months"] == block_months
    assert result["projection"]["model"]["paths"] == 200
    assert len(result["projection"]["dates"]) == 13
    assert result["synthetic"] is True
    assert all(asset["synthetic"] for asset in result["provenance"])
    expected_columns = [source.symbols.index(symbol) for symbol in selected]
    np.testing.assert_allclose(result["input_snapshot"]["returns"], source.returns[:, expected_columns])
    for symbol in selected:
        index = source.symbols.index(symbol)
        expected = 100 * source.prices[:, index] / source.prices[-1, index]
        np.testing.assert_allclose(result["history"]["asset_indices"][symbol], expected)


def test_http_block_length_changes_projection_and_repeats_with_same_inputs(tmp_path):
    """Changing only block length reaches the sampler, not just response metadata."""
    source = PresetHistory()
    app, _ = bootstrap(tmp_path, PROVIDERS={"live": source})
    client = app.test_client()
    boot = client.get("/api/bootstrap").get_json()
    preset = next(item for item in boot["examples_by_mode"]["live"] if item["id"] == "balanced")
    config = deepcopy(preset["config"])
    config.update(paths=200, horizon_years=1, end_month="2026-10")

    results = {}
    for block_months in (1, 3, 6, 12, 1):
        config["block_months"] = block_months
        response = client.post(
            "/api/analyze", json=config, headers={"X-CSRF-Token": boot["csrf_token"]}
        )
        assert response.status_code == 200, response.get_json()
        result = response.get_json()
        projection = result["projection"]
        assert result["config"]["block_months"] == block_months
        assert projection["model"]["block_months"] == block_months
        assert projection["model"]["seed"] == config["seed"]

        if results:
            baseline = results[1]
            assert result["config"] == {**baseline["config"], "block_months": block_months}
            assert result["input_snapshot"] == baseline["input_snapshot"]
            assert result["history"] == baseline["history"]

        if block_months in results:
            # Returning to the original setting reproduces its numerical result.
            assert projection == results[block_months]["projection"]
        else:
            for previous in results.values():
                # This nonconstant fixture has serial dependence. No claim is
                # made that increasing block length must widen a distribution.
                assert projection["quantiles"] != previous["projection"]["quantiles"]
                assert projection["heatmap_log"]["mass"] != previous["projection"]["heatmap_log"]["mass"]
            results[block_months] = result
