"""HTTP integration without external network access."""

from copy import deepcopy
import csv
import io

import pytest

from app import create_app
from defaults import DEMO_CONFIG as DEFAULT_CONFIG


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True, "SECRET_KEY": "test-only-secret", "DATABASE": str(tmp_path / "workspace.sqlite3"),
        "CSV_DIRECTORY": str(tmp_path / "missing-csv"), "LIVE_DATA_ENABLED": False,
        "FRED_API_KEY": None,
    })


def started_client(app):
    client = app.test_client()
    bootstrap = client.get("/api/bootstrap")
    assert bootstrap.status_code == 200
    return client, {"X-CSRF-Token": bootstrap.get_json()["csrf_token"]}


def payload(**changes):
    result = deepcopy(DEFAULT_CONFIG)
    result.update(paths=200)
    result.update(changes)
    return result


def test_bootstrap_and_analysis_deliver_complete_offline_result(app):
    client, headers = started_client(app)
    response = client.post("/api/analyze", json=payload(), headers=headers)
    assert response.status_code == 200
    result = response.get_json()
    assert result["synthetic"] is True
    assert len(result["history"]["dates"]) == 121
    assert result["projection"]["quantiles"]["p50"][0] == 10_000
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_csrf_requires_matching_workspace_token_for_all_mutations(app):
    first, first_headers = started_client(app)
    second, second_headers = started_client(app)
    assert first_headers != second_headers
    for headers in ({}, {"X-CSRF-Token": "incorrect"}, first_headers):
        response = second.post("/api/analyze", json=payload(), headers=headers)
        assert response.status_code == 403
        assert "error" in response.get_json()
    assert first.post("/api/portfolios", json={"config": payload()}).status_code == 403
    assert first.delete("/api/portfolios/unknown").status_code == 403


def test_non_ascii_csrf_header_is_rejected_without_server_error(app):
    client, _ = started_client(app)
    response = client.post("/api/analyze", json=payload(), headers={"X-CSRF-Token": "é"})
    assert response.status_code == 403
    assert "error" in response.get_json()


def test_invalid_settings_and_malformed_json_return_actionable_client_errors(app):
    client, headers = started_client(app)
    for body in ([], {"positions": []}, payload(initial_capital=-1),
                 payload(duration_inputs=[{"symbol": "IEF", "duration": 5, "yield_type": []}])):
        response = client.post("/api/analyze", json=body, headers=headers)
        assert response.status_code == 400
        assert response.get_json()["error"]
    malformed = client.post("/api/analyze", data="{broken", content_type="application/json", headers=headers)
    assert malformed.status_code == 400


def test_out_of_range_json_integer_is_a_client_error_not_an_overflow(app):
    client, headers = started_client(app)
    response = client.post("/api/analyze", json=payload(initial_capital=10**400), headers=headers)
    assert response.status_code == 400
    assert response.get_json()["error"]


def test_http_workspace_crud_is_isolated_and_saves_canonical_values(app):
    first, headers = started_client(app)
    second, second_headers = started_client(app)
    settings = payload(duration_inputs=[{"symbol": " ief ", "duration": 5,
        "yield_type": "nominal", "as_of": "2024-12-31", "source": " Issuer document "}])
    response = first.post("/api/portfolios", json={"name": "Saved", "config": settings}, headers=headers)
    assert response.status_code == 200
    saved = response.get_json()["portfolio"]
    assert saved["config"]["duration_inputs"][0]["symbol"] == "IEF"
    assert saved["config"]["duration_inputs"][0]["source"] == "Issuer document"
    assert saved["config"]["name"] == "Saved"
    assert second.get("/api/bootstrap").get_json()["portfolios"] == []
    forbidden = second.post("/api/portfolios", json={"id": saved["id"], "config": settings}, headers=second_headers)
    assert forbidden.status_code == 400
    assert second.delete(f"/api/portfolios/{saved['id']}", headers=second_headers).status_code == 404
    renamed = first.post("/api/portfolios", json={"id": saved["id"], "name": "Renamed", "config": settings}, headers=headers)
    assert renamed.status_code == 200
    records = first.get("/api/bootstrap").get_json()["portfolios"]
    assert len(records) == 1 and records[0]["name"] == "Renamed"
    assert first.delete(f"/api/portfolios/{saved['id']}", headers=headers).status_code == 200
    assert first.get("/api/bootstrap").get_json()["portfolios"] == []


def test_disabled_live_and_unconfigured_csv_have_specific_errors(app):
    client, headers = started_client(app)
    live = client.post("/api/analyze", json=payload(data_mode="live"), headers=headers)
    assert live.status_code == 422
    assert "disabled" in live.get_json()["error"]
    missing = client.post("/api/analyze", json=payload(data_mode="csv"), headers=headers)
    assert missing.status_code == 422
    assert "assets.json" in missing.get_json()["error"]


def test_unavailable_fred_is_disclosed_without_breaking_the_app(app, monkeypatch):
    monkeypatch.setattr(app.extensions["fred_provider"], "context", lambda: {
        "series": {}, "warnings": ["FRED is unavailable; try again later."], "available": False,
    })
    client, _ = started_client(app)
    response = client.get("/api/macro")
    assert response.status_code == 200
    assert response.get_json()["series"] == []
    assert "unavailable" in response.get_json()["warnings"][0]


def test_history_export_includes_provenance_and_all_monthly_rows(app):
    client, headers = started_client(app)
    response = client.post("/api/export", json=payload(), headers=headers)
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert "portfolio_history.csv" in response.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
    assert rows[0][:3] == ["data_mode", "demo", "input_sha256"]
    assert len(rows[0][3]) == 64
    assert rows[1] == ["date", "portfolio_value", "total_deposited", "monthly_return", "drawdown"]
    assert len(rows) == 123
    assert float(rows[2][1]) == 10_000
    assert rows[2][3] == ""
    assert rows[-1][0].startswith("2026-10")
    assert float(rows[-1][2]) == 40_000
