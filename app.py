"""Flask delivery layer. The financial engine is independently importable."""

import argparse
from copy import deepcopy
import csv
from datetime import timedelta
import io
import os
from pathlib import Path
import secrets
import threading
from uuid import uuid4

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, send_file, session
from werkzeug.exceptions import HTTPException

from defaults import DEFAULT_CONFIG, DEMO_CONFIG, examples
from engine.cache import CachedProvider, SQLiteCache
from engine.data import DataError
from engine.fixed_income import DurationError
from engine.portfolio import ConfigError, MAX_HORIZON_YEARS, MAX_POSITIONS, MAX_RETURN_CELLS
from engine.providers.csv import CSVProvider
from engine.providers.demo import DEMO_END_MONTH, DemoProvider
from engine.providers.fred import FredProvider
from engine.providers.yahoo import YahooProvider
from engine.service import AnalysisService, canonical_payload
from storage import PortfolioStore, StoreError


ROOT = Path(__file__).resolve().parent
VERSION = "1.2.0"


def _secret(instance_path):
    supplied = os.getenv("SECRET_KEY")
    if supplied:
        return supplied
    path = Path(instance_path) / "session.key"
    try:
        with path.open("x") as file:
            file.write(secrets.token_hex(32))
        path.chmod(0o600)
    except FileExistsError:
        pass
    return path.read_text().strip()


def create_app(test_config=None):
    load_dotenv(ROOT / ".env")
    app = Flask(__name__, instance_path=str(ROOT / "instance"))
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.from_mapping(
        SECRET_KEY=_secret(app.instance_path),
        DATABASE=str(Path(app.instance_path) / "portfolio_builder.sqlite3"),
        CSV_DIRECTORY=os.getenv("CSV_DIRECTORY", str(ROOT / "data" / "user")),
        LIVE_DATA_ENABLED=os.getenv("LIVE_DATA_ENABLED", "1") == "1",
        FRED_API_KEY=os.getenv("FRED_API_KEY"),
        TEMPLATES_AUTO_RELOAD=True,
        SESSION_COOKIE_NAME="portfolio_builder_session",
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=180), MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    store = PortfolioStore(app.config["DATABASE"])
    cache = SQLiteCache(app.config["DATABASE"])
    providers = {"demo": DemoProvider(), "live": CachedProvider(YahooProvider(), cache, namespace="yahoo")}

    def provider_for_mode(mode):
        custom = app.config.get("PROVIDERS")
        if custom and mode in custom:
            return custom[mode]
        if mode == "csv":
            return CSVProvider(app.config["CSV_DIRECTORY"])
        if mode == "live" and not app.config["LIVE_DATA_ENABLED"]:
            raise DataError("Live data is disabled on this installation. Choose the demo or CSV source.")
        if mode not in providers:
            raise ConfigError("Select demo, live or csv data.")
        return providers[mode]

    fred = app.config.get("FRED_PROVIDER") or FredProvider(api_key=app.config["FRED_API_KEY"], cache=cache)
    service = AnalysisService(provider_for_mode, DEMO_END_MONTH, risk_free_provider=fred)
    app.extensions["portfolio_service"] = service
    app.extensions["portfolio_store"] = store
    app.extensions["fred_provider"] = fred
    analysis_slot = threading.BoundedSemaphore(1)

    @app.before_request
    def browser_workspace_and_csrf():
        if request.path.startswith("/api/"):
            if "workspace_id" not in session:
                session["workspace_id"] = str(uuid4())
                session["csrf_token"] = secrets.token_urlsafe(32)
                session.permanent = True
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                supplied = request.headers.get("X-CSRF-Token", "")
                if not supplied.isascii() or not secrets.compare_digest(supplied, session["csrf_token"]):
                    return jsonify(error="This page's session has expired. Reload it before saving or running analysis."), 403

    @app.after_request
    def response_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'"
        )
        return response

    @app.errorhandler(ConfigError)
    @app.errorhandler(DurationError)
    @app.errorhandler(StoreError)
    def invalid_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(DataError)
    def unavailable_data(error):
        return jsonify(error=str(error)), 422

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/health")
    def health():
        return jsonify(status="ok", version=VERSION)

    @app.get("/vendor/plotly.min.js")
    def plotly_bundle():
        import plotly
        path = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
        return send_file(path, mimetype="text/javascript", max_age=86400)

    @app.get("/api/bootstrap")
    def bootstrap():
        modes = []
        if app.config["LIVE_DATA_ENABLED"]:
            modes.append({"id": "live", "label": "Live Yahoo Finance"})
        modes.append({"id": "demo", "label": "Synthetic demo"})
        modes.append({"id": "csv", "label": "Local CSV dataset"})
        mode = "live" if app.config["LIVE_DATA_ENABLED"] else "demo"
        default = DEFAULT_CONFIG if mode == "live" else DEMO_CONFIG
        portfolios = store.list(session["workspace_id"])
        for record in portfolios:
            # Adapt only the response. The stored original remains until the
            # user explicitly saves this portfolio under the new horizon cap.
            horizon = record["config"].get("horizon_years")
            if type(horizon) is int and horizon > MAX_HORIZON_YEARS:
                record["config"]["horizon_years"] = MAX_HORIZON_YEARS
                record["migration_note"] = (
                    f"The saved {horizon}-year future horizon was set to the new "
                    f"{MAX_HORIZON_YEARS}-year maximum. Save to retain this change."
                )
        return jsonify(version=VERSION, data_modes=modes, default_config=deepcopy(default),
                       demo_config=deepcopy(DEMO_CONFIG),
                       examples=examples(mode), portfolios=portfolios,
                       csrf_token=session["csrf_token"], demo_end_month=DEMO_END_MONTH,
                       limits={"assets": MAX_POSITIONS, "paths": 10000, "portfolios": 20,
                               "horizon_years": MAX_HORIZON_YEARS, "return_cells": MAX_RETURN_CELLS},
                       risk_free_auto=True,
                       fred_configured=bool(app.config["FRED_API_KEY"]))

    @app.get("/api/search")
    def search():
        query = request.args.get("q", "").strip()
        if not 1 <= len(query) <= 80:
            raise ConfigError("Search using 1 to 80 characters of a ticker or name.")
        provider = provider_for_mode(request.args.get("mode", "demo"))
        return jsonify(results=provider.search(query), warnings=[])

    def analyze_request():
        if not request.is_json:
            raise ConfigError("Send a JSON portfolio configuration.")
        if not analysis_slot.acquire(blocking=False):
            return None
        try:
            try:
                return service.analyze(request.get_json())
            except (DataError, ConfigError, DurationError):
                raise
            except (ValueError, FloatingPointError) as exc:
                raise ConfigError(f"The calculation could not be completed: {exc}") from exc
        finally:
            analysis_slot.release()

    @app.post("/api/analyze")
    def analyze():
        result = analyze_request()
        if result is None:
            return jsonify(error="Another calculation is running. Please try again in a moment."), 429
        return jsonify(result)

    @app.post("/api/portfolios")
    def save_portfolio():
        payload = request.get_json()
        if not isinstance(payload, dict):
            raise ConfigError("Send a portfolio object to save.")
        config = canonical_payload(payload.get("config"))
        saved = store.save(session["workspace_id"], payload.get("name", config["name"]), config, payload.get("id"))
        return jsonify(portfolio=saved)

    @app.delete("/api/portfolios/<portfolio_id>")
    def delete_portfolio(portfolio_id):
        if not store.delete(session["workspace_id"], portfolio_id):
            return jsonify(error="Portfolio not found in this browser workspace."), 404
        return jsonify(deleted=True)

    @app.get("/api/macro")
    def macro():
        context = fred.context()
        series = [{"series_id": item["series_id"], "label": item["name"], "value": item["latest"]["value"],
                   "units": item["units"], "date": item["latest"]["date"],
                   "source": item["source"], "retrieved_at": item["retrieved_at"]}
                  for item in context["series"].values() if item.get("latest")]
        return jsonify(series=series, warnings=context.get("warnings", []))

    @app.get("/api/rates/history")
    def rate_history():
        years = request.args.get("years", "15")
        if years not in {"5", "10", "15"}:
            raise ConfigError("Treasury history must be 5, 10 or 15 years.")
        return jsonify(fred.rate_history(years=int(years), end=request.args.get("end")))

    @app.post("/api/export")
    def export_csv():
        result = analyze_request()
        if result is None:
            return jsonify(error="Another calculation is running. Try again in a moment."), 429
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["data_mode", result["config"]["data_mode"], "input_sha256", result["input_snapshot"]["sha256"]])
        writer.writerow(["date", "portfolio_value", "total_deposited", "monthly_return", "drawdown"])
        history = result["history"]
        for i, day in enumerate(history["dates"]):
            writer.writerow([day, history["wealth"][i], history["contributed"][i],
                             "" if i == 0 else history["monthly_returns"][i - 1], history["drawdown"][i]])
        return Response(output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=portfolio_history.csv"})

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Portfolio Builder locally.")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "5000")))
    # The managed preview runner appends this Vite-compatible flag. Flask
    # already fails rather than selecting a different port if this one is busy.
    parser.add_argument("--strictPort", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    create_app().run(host=args.host, port=args.port, debug=False)
