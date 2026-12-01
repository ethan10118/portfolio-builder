"""HTTP integration for new defaults, Treasury context, and saved portfolios."""

from copy import deepcopy

import pytest

from app import create_app
from defaults import DEFAULT_CONFIG, DEMO_CONFIG


class StubFred:
    def __init__(self):
        self.calls = []

    def rate_history(self, years=15, end=None):
        self.calls.append((years, end))
        return {"available": True, "series": {"DGS3MO": {
            "name": "3-month Treasury yield", "units": "Percent per year",
            "observations": [{"date": "2024-01-02", "value": 5.4}],
        }}, "warnings": []}


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "SECRET_KEY": "test-only",
                       "DATABASE": str(tmp_path / "test.sqlite3"),
                       "LIVE_DATA_ENABLED": True, "FRED_PROVIDER": StubFred()})


def start(app):
    client = app.test_client()
    boot = client.get("/api/bootstrap").get_json()
    return client, boot, {"X-CSRF-Token": boot["csrf_token"]}


def test_bootstrap_selects_live_starter_without_contacting_market_provider(app):
    _, boot, _ = start(app)
    assert boot["default_config"] == DEFAULT_CONFIG
    assert boot["data_modes"][0]["id"] == "live"
    assert len(boot["default_config"]["positions"]) == 15
    assert boot["limits"]["horizon_years"] == 10
    assert boot["limits"]["assets"] == 40
    assert boot["demo_config"] == DEMO_CONFIG
    assert app.extensions["fred_provider"].calls == []


def test_live_disabled_bootstrap_is_explicitly_usable_offline(app):
    app.config["LIVE_DATA_ENABLED"] = False
    _, boot, _ = start(app)
    assert boot["default_config"] == DEMO_CONFIG
    assert {mode["id"] for mode in boot["data_modes"]} == {"demo", "csv"}


def test_existing_portfolio_is_not_replaced_with_new_preset(app):
    client, _, headers = start(app)
    saved = client.post("/api/portfolios", json={"config": DEMO_CONFIG}, headers=headers).get_json()["portfolio"]
    portfolios = client.get("/api/bootstrap").get_json()["portfolios"]
    assert len(portfolios) == 1
    assert portfolios[0]["id"] == saved["id"]
    assert portfolios[0]["config"]["positions"] == DEMO_CONFIG["positions"]
    assert portfolios[0]["config"]["data_mode"] == "demo"


def test_legacy_horizon_is_adapted_with_notice_but_not_overwritten_in_store(app):
    client, _, _ = start(app)
    with client.session_transaction() as session:
        owner = session["workspace_id"]
    legacy = {**deepcopy(DEMO_CONFIG), "horizon_years": 30}
    app.extensions["portfolio_store"].save(owner, "Legacy portfolio", legacy)
    record = client.get("/api/bootstrap").get_json()["portfolios"][0]
    assert record["config"]["horizon_years"] == 10
    assert "30-year" in record["migration_note"]
    assert app.extensions["portfolio_store"].list(owner)[0]["config"]["horizon_years"] == 30


def test_treasury_history_uses_requested_window_and_keeps_provider_values(app):
    client, _, _ = start(app)
    result = client.get("/api/rates/history?years=15&end=2024-01-03").get_json()
    assert result["series"]["DGS3MO"]["observations"] == [{"date": "2024-01-02", "value": 5.4}]
    assert app.extensions["fred_provider"].calls == [(15, "2024-01-03")]


@pytest.mark.parametrize("years", ["0", "16", "all", "15.0", ""])
def test_treasury_history_rejects_invalid_window_before_provider(app, years):
    client, _, _ = start(app)
    assert client.get(f"/api/rates/history?years={years}").status_code == 400
    assert app.extensions["fred_provider"].calls == []
