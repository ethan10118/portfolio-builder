"""Production configuration and HTTP boundary checks without market-data calls."""

from copy import deepcopy
import sqlite3

import pytest

from app import ROOT, VERSION, create_app
from defaults import DEFAULT_CONFIG, DEMO_CONFIG
from engine.data import DataError
from engine.service import validate_payload
from runtime_limits import DEFAULT_LIMITS
from settings import app_settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ("APP_ENV", "INSTANCE_PATH", "SECRET_KEY", "TRUSTED_HOSTS", "RENDER_EXTERNAL_HOSTNAME",
                 "LIVE_DATA_ENABLED", "FRED_ENABLED", "FRED_CACHE_ENABLED", "RATE_LIMIT_ENABLED",
                 "MAX_SIMULATION_CELLS", "COOKIE_SECURE", "FRED_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def config(tmp_path, **changes):
    result = {
        "TESTING": True, "APP_ENV": "production", "INSTANCE_PATH": str(tmp_path / "persistent"),
        "SECRET_KEY": "test-key-" + "x" * 40, "TRUSTED_HOSTS": ["portfolio.example.test"],
        "CSV_DIRECTORY": str(tmp_path / "unconfigured-csv"), "RATE_LIMIT_ENABLED": False,
    }
    result.update(changes)
    return result


def started(app):
    client = app.test_client()
    base = {"base_url": "https://portfolio.example.test"}
    response = client.get("/api/bootstrap", **base)
    assert response.status_code == 200
    return client, base, {"X-CSRF-Token": response.get_json()["csrf_token"]}, response


def payload(**changes):
    value = deepcopy(DEMO_CONFIG)
    value.update(paths=200)
    value.update(changes)
    return value


@pytest.mark.parametrize("changes, message", [
    ({"SECRET_KEY": None}, "SECRET_KEY"),
    ({"SECRET_KEY": "short"}, "SECRET_KEY"),
    ({"INSTANCE_PATH": None}, "INSTANCE_PATH"),
    ({"INSTANCE_PATH": "relative"}, "absolute"),
    ({"TRUSTED_HOSTS": []}, "TRUSTED_HOSTS"),
    ({"TRUSTED_HOSTS": [".example.test"]}, "exact hostnames"),
    ({"TRUSTED_HOSTS": ["https://example.test"]}, "exact hostnames"),
    ({"TRUSTED_HOSTS": ["*"]}, "exact hostnames"),
    ({"SESSION_COOKIE_SECURE": False}, "secure session"),
    ({"DEBUG": True}, "DEBUG"),
    ({"MAX_SIMULATION_CELLS": 24_000_001}, "MAX_SIMULATION_CELLS"),
    ({"MAX_SIMULATION_CELLS": True}, "integer"),
    ({"MAX_SIMULATION_CELLS": 960_000.5}, "integer"),
])
def test_production_refuses_unsafe_or_invalid_startup_settings(tmp_path, changes, message):
    with pytest.raises(RuntimeError, match=message):
        create_app(config(tmp_path, **changes))


def test_production_uses_persistent_path_and_does_not_create_local_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "portfolio-builder.onrender.com")
    app = create_app(config(tmp_path))
    assert app.config["DATABASE"] == str(tmp_path / "persistent" / "portfolio_builder.sqlite3")
    assert not (tmp_path / "persistent" / "session.key").exists()
    assert app.config["TRUSTED_HOSTS"] == ["portfolio.example.test", "portfolio-builder.onrender.com"]
    assert not app.debug and not app.config["TEMPLATES_AUTO_RELOAD"]
    assert app.test_client().get("/health", base_url="https://portfolio-builder.onrender.com").status_code == 200
    assert app.test_client().get("/health", base_url="https://attacker.example").status_code == 400


def test_production_headers_cookie_and_defaults_are_explicit(tmp_path):
    app = create_app(config(tmp_path))
    client, base, _, response = started(app)
    cookie = response.headers["Set-Cookie"]
    assert all(attribute in cookie for attribute in ("Secure", "HttpOnly", "SameSite=Lax"))
    assert "Domain=" not in cookie
    boot = response.get_json()
    assert boot["production"] is True
    assert boot["version"] == VERSION
    assert boot["limits"]["return_cells"] == 12_000_000
    assert boot["default_config"]["data_mode"] == "demo"
    assert {mode["id"] for mode in boot["data_modes"]} == {"demo"}
    assert not boot["fred_enabled"] and not boot["risk_free_auto"]
    for route in ("/", "/api/bootstrap", "/health"):
        response = client.get(route, **base)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert response.headers["Strict-Transport-Security"] == "max-age=31536000"


def test_local_settings_keep_existing_secret_and_live_default(tmp_path):
    first = app_settings(ROOT, {"INSTANCE_PATH": str(tmp_path)})
    second = app_settings(ROOT, {"INSTANCE_PATH": str(tmp_path)})
    assert first["SECRET_KEY"] == second["SECRET_KEY"] == (tmp_path / "session.key").read_text()
    assert first["LIVE_DATA_ENABLED"] and first["FRED_ENABLED"]
    assert not first["FRED_CACHE_ENABLED"]
    assert first["MAX_SIMULATION_CELLS"] == 24_000_000
    assert not first["RATE_LIMIT_ENABLED"] and not first["SESSION_COOKIE_SECURE"]


def test_csv_mode_only_appears_for_a_valid_manifest(tmp_path):
    app = create_app(config(tmp_path, CSV_DIRECTORY=str(ROOT / "data" / "demo")))
    _, _, _, response = started(app)
    assert response.get_json()["csv_enabled"] is True
    assert {mode["id"] for mode in response.get_json()["data_modes"]} == {"demo", "csv"}


def test_disabled_sources_cannot_be_bypassed_and_manual_sharpe_still_works(tmp_path):
    class UnexpectedProvider:
        def search(self, *args):
            pytest.fail("Disabled live mode contacted its provider")

        def series(self, *args, **kwargs):
            pytest.fail("Disabled FRED contacted its provider")

    app = create_app(config(tmp_path, PROVIDERS={"live": UnexpectedProvider()}, FRED_PROVIDER=UnexpectedProvider()))
    client, base, headers, _ = started(app)
    assert client.get("/api/search?q=AAPL&mode=live", **base).status_code == 422
    assert client.get("/api/macro", **base).status_code == 503
    assert client.get("/api/rates/history", **base).status_code == 503
    with pytest.raises(DataError, match="disabled"):
        app.extensions["fred_provider"].series("DGS3MO")
    result = client.post("/api/analyze", json=payload(risk_free_rate=0.03), headers=headers, **base)
    assert result.status_code == 200
    assert result.get_json()["history"]["risk_free"]["mode"] == "manual"
    assert result.get_json()["history"]["metrics"]["sharpe_ratio"] is not None


def test_compute_cap_is_checked_before_any_source_or_simulation(tmp_path):
    app = create_app(config(tmp_path))
    client, base, headers, _ = started(app)
    # 18M cells passes the engine's 24M local cap but exceeds deployment's 12M.
    large = {**DEFAULT_CONFIG, "paths": 10000}
    for route in ("/api/analyze", "/api/export"):
        result = client.post(route, json=large, headers=headers, **base)
        assert result.status_code == 400
        assert "6,666 paths" in result.get_json()["error"]


@pytest.mark.parametrize("live", [False, True])
def test_small_host_budget_fits_fresh_presets_without_mutating_saved_settings(tmp_path, live):
    originals = deepcopy((DEFAULT_CONFIG, DEMO_CONFIG))
    app = create_app(config(tmp_path, MAX_SIMULATION_CELLS=960_000, LIVE_DATA_ENABLED=live))
    client, base, headers, response = started(app)
    boot = response.get_json()
    assert boot["default_config"]["paths"] == (500 if live else 1000)
    assert boot["demo_config"]["paths"] == 1000
    fresh = [boot["default_config"], boot["demo_config"], *(item["config"] for item in boot["examples"])]
    for preset in fresh:
        parsed, _ = validate_payload(preset)
        assert parsed.paths in {200, 500, 1000, 4000, 5000, 10000}
        assert parsed.paths * parsed.horizon_months * len(parsed.positions) <= 960_000
        assert parsed.horizon_years == 10
    assert boot["default_config"]["positions"] == (DEFAULT_CONFIG if live else DEMO_CONFIG)["positions"]
    saved = client.post("/api/portfolios", json={"config": DEMO_CONFIG}, headers=headers, **base)
    assert saved.status_code == 200
    record = client.get("/api/bootstrap", **base).get_json()["portfolios"][0]
    assert record["config"]["paths"] == DEMO_CONFIG["paths"] == 10000
    assert (DEFAULT_CONFIG, DEMO_CONFIG) == originals


def test_busy_analysis_and_failed_calculation_always_release_the_slot(tmp_path, monkeypatch):
    app = create_app(config(tmp_path))
    client, base, headers, _ = started(app)
    slot = app.extensions["analysis_slot"]
    assert slot.acquire(blocking=False)
    try:
        response = client.post("/api/analyze", json=payload(), headers=headers, **base)
        assert response.status_code == 429 and response.headers["Retry-After"] == "3"
    finally:
        slot.release()
    def fail(_):
        raise DataError("Provider unavailable")
    monkeypatch.setattr(app.extensions["portfolio_service"], "analyze", fail)
    assert client.post("/api/analyze", json=payload(), headers=headers, **base).status_code == 422
    assert slot.acquire(blocking=False)
    slot.release()


def test_read_provider_gate_rejects_busy_and_releases_after_failures(tmp_path):
    class FailedProvider:
        def search(self, _):
            raise DataError("Search unavailable")
    app = create_app(config(tmp_path, PROVIDERS={"demo": FailedProvider()}))
    client, base, _, _ = started(app)
    gate = app.extensions["provider_slots"]
    assert gate.acquire(blocking=False) and gate.acquire(blocking=False)
    try:
        response = client.get("/api/search?q=apple", **base)
        assert response.status_code == 429 and response.headers["Retry-After"] == "2"
    finally:
        gate.release()
        gate.release()
    assert client.get("/api/search?q=apple", **base).status_code == 422
    assert gate.acquire(blocking=False) and gate.acquire(blocking=False)
    gate.release()
    gate.release()


def test_http_rate_limits_apply_before_work_and_ignore_untrusted_forwarded_for(tmp_path):
    limits = {**DEFAULT_LIMITS, "search": (1, 100)}
    app = create_app(config(tmp_path, RATE_LIMIT_ENABLED=True, RATE_LIMITS=limits))
    client, base, _, _ = started(app)
    assert client.get("/api/search?q=apple", **base).status_code == 200
    result = client.get("/api/search?q=microsoft", headers={"X-Forwarded-For": "198.51.100.22"}, **base)
    assert result.status_code == 429
    assert 1 <= int(result.headers["Retry-After"]) <= 60
    # Basic navigation remains usable after the separate search allowance runs out.
    assert client.get("/api/bootstrap", **base).status_code == 200


def test_saved_portfolio_and_session_survive_app_restart(tmp_path):
    settings = config(tmp_path)
    first = create_app(settings)
    client, base, headers, _ = started(first)
    response = client.post("/api/portfolios", json={"config": payload(), "name": "Keep me"}, headers=headers, **base)
    assert response.status_code == 200
    cookie = client.get_cookie("portfolio_builder_session", domain="portfolio.example.test")
    second = create_app(settings)
    returning = second.test_client()
    returning.set_cookie("portfolio_builder_session", cookie.value, domain="portfolio.example.test")
    records = returning.get("/api/bootstrap", **base).get_json()["portfolios"]
    assert len(records) == 1 and records[0]["name"] == "Keep me"
    fresh = second.test_client().get("/api/bootstrap", **base).get_json()
    assert fresh["portfolios"] == []


def test_health_verifies_schema_and_unexpected_errors_do_not_expose_details(tmp_path, monkeypatch):
    app = create_app(config(tmp_path))
    client, base, headers, _ = started(app)
    def fail(_):
        raise RuntimeError("private server diagnostic")
    monkeypatch.setattr(app.extensions["portfolio_service"], "analyze", fail)
    response = client.post("/api/analyze", json=payload(), headers=headers, **base)
    assert response.status_code == 500
    assert "private server diagnostic" not in response.get_data(as_text=True)
    with sqlite3.connect(app.config["DATABASE"]) as connection:
        connection.execute("DROP TABLE portfolios")
    response = client.get("/health", **base)
    assert response.status_code == 503 and response.get_json()["status"] == "unavailable"


def test_production_csrf_still_rejects_cross_workspace_mutations(tmp_path):
    app = create_app(config(tmp_path))
    first, base, first_headers, _ = started(app)
    second, _, second_headers, _ = started(app)
    assert first_headers != second_headers
    assert second.post("/api/portfolios", json={"config": payload()}, headers=first_headers, **base).status_code == 403
    assert first.post("/api/analyze", json=payload(), **base).status_code == 403
    assert first.delete("/api/portfolios/unknown", **base).status_code == 403
