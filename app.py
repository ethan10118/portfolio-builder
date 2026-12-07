"""Flask delivery layer. The financial engine is independently importable."""

import argparse
from contextlib import closing, contextmanager
from copy import deepcopy
import csv
import io
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from uuid import uuid4

from flask import Flask, Response, jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException, TooManyRequests

from assets import serve_plotly_bundle
from defaults import DEFAULT_CONFIG, DEMO_CONFIG, examples
from engine.cache import CachedProvider, SQLiteCache
from engine.data import DataError
from engine.fixed_income import DurationError
from engine.portfolio import ConfigError, MAX_HORIZON_YEARS, MAX_POSITIONS
from engine.providers.csv import CSVProvider
from engine.providers.demo import DEMO_END_MONTH, DemoProvider
from engine.providers.fred import FredProvider
from engine.providers.yahoo import YahooProvider
from engine.service import AnalysisService, canonical_payload, validate_payload
from runtime_limits import RequestLimiter
from settings import app_settings
from storage import PortfolioStore, StoreError


ROOT = Path(__file__).resolve().parent
VERSION = "1.5.0"


class DisabledFredProvider:
    """An explicit unavailable benchmark; it never makes an HTTP request."""

    def series(self, *args, **kwargs):
        raise DataError("Historical Treasury rates are disabled on this installation. Enter a manual risk-free assumption to calculate Sharpe.")


def create_app(test_config=None):
    settings = app_settings(ROOT, test_config)
    app = Flask(__name__, instance_path=settings["INSTANCE_PATH"])
    app.config.from_mapping(settings)
    store = PortfolioStore(app.config["DATABASE"])
    cache = SQLiteCache(app.config["DATABASE"])
    providers = {"demo": DemoProvider(), "live": CachedProvider(YahooProvider(), cache, namespace="yahoo")}

    def provider_for_mode(mode):
        if mode == "live" and not app.config["LIVE_DATA_ENABLED"]:
            raise DataError("Live data is disabled on this installation. Choose the demo or CSV source.")
        custom = app.config.get("PROVIDERS")
        if custom and mode in custom:
            return custom[mode]
        if mode == "csv":
            return CSVProvider(app.config["CSV_DIRECTORY"])
        if mode not in providers:
            raise ConfigError("Select demo, live or csv data.")
        return providers[mode]

    fred = DisabledFredProvider()
    if app.config["FRED_ENABLED"]:
        fred = app.config.get("FRED_PROVIDER") or FredProvider(
            api_key=app.config["FRED_API_KEY"],
            cache=cache if app.config["FRED_CACHE_ENABLED"] else None,
        )
    service = AnalysisService(provider_for_mode, DEMO_END_MONTH, risk_free_provider=fred)
    app.extensions["portfolio_service"] = service
    app.extensions["portfolio_store"] = store
    app.extensions["fred_provider"] = fred
    analysis_slot = threading.BoundedSemaphore(1)
    provider_slots = threading.BoundedSemaphore(2)
    limiter = RequestLimiter(app.config.get("RATE_LIMITS"))
    app.extensions["request_limiter"] = limiter
    app.extensions["analysis_slot"] = analysis_slot
    app.extensions["provider_slots"] = provider_slots

    @contextmanager
    def provider_slot():
        if not provider_slots.acquire(blocking=False):
            raise TooManyRequests("Data lookups are busy. Please try again in a moment.", retry_after=2)
        try:
            yield
        finally:
            provider_slots.release()

    @app.before_request
    def browser_workspace_and_csrf():
        if request.path.startswith("/api/"):
            if app.config["RATE_LIMIT_ENABLED"]:
                category = {
                    "analyze": "analysis", "export_csv": "analysis", "search": "search",
                    "macro": "rates", "rate_history": "rates",
                    "save_portfolio": "save", "delete_portfolio": "save",
                }.get(request.endpoint)
                for budget in ("api", category):
                    if budget is None:
                        continue
                    retry = limiter.allow(request.remote_addr or "unknown", budget)
                    if retry:
                        raise TooManyRequests("Too many requests. Please wait before trying again.", retry_after=retry)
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
        if request.path.startswith("/api/") or request.path in {"/", "/health"}:
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Frame-Options"] = "DENY"
        if app.config["PRODUCTION"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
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
        response = jsonify(error=error.description)
        response.status_code = error.code
        if isinstance(error, TooManyRequests) and error.retry_after is not None:
            response.headers["Retry-After"] = str(error.retry_after)
        return response

    @app.errorhandler(Exception)
    def unexpected_error(error):
        app.logger.exception("An application request failed.")
        return jsonify(error="The server could not complete this request. Please try again later."), 500

    @app.get("/")
    def index():
        return render_template("index.html", version=VERSION)

    @app.get("/health")
    def health():
        try:
            # mode=ro avoids accidentally recreating a missing persistent DB.
            uri = Path(app.config["DATABASE"]).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as connection:
                connection.execute("SELECT id FROM portfolios LIMIT 1").fetchone()
        except sqlite3.Error:
            app.logger.exception("Database health check failed.")
            return jsonify(status="unavailable", version=VERSION), 503
        return jsonify(status="ok", version=VERSION)

    @app.get("/vendor/plotly.min.js")
    def plotly_bundle():
        return serve_plotly_bundle()

    def fresh_preset(config):
        """Fit new examples to this host without rewriting saved user choices."""
        result = deepcopy(config)
        cells_per_path = len(result["positions"]) * result["horizon_years"] * 12
        allowed = min(result["paths"], app.config["MAX_SIMULATION_CELLS"] // cells_per_path)
        result["paths"] = max(paths for paths in (200, 500, 1000, 4000, 5000, 10000) if paths <= allowed)
        return result

    @app.get("/api/bootstrap")
    def bootstrap():
        modes = []
        if app.config["LIVE_DATA_ENABLED"]:
            modes.append({"id": "live", "label": "Live Yahoo Finance"})
        modes.append({"id": "demo", "label": "Synthetic demo"})
        csv_provider = app.config.get("PROVIDERS", {}).get("csv")
        if csv_provider is None:
            try:
                csv_provider = CSVProvider(app.config["CSV_DIRECTORY"])
            except DataError:
                pass
        csv_enabled = csv_provider is not None
        if csv_enabled:
            modes.append({"id": "csv", "label": "Configured CSV dataset"})
        mode = "live" if app.config["LIVE_DATA_ENABLED"] else "demo"
        default = DEFAULT_CONFIG if mode == "live" else DEMO_CONFIG
        # Preset availability is local metadata only. Actual prices and profiles
        # are requested by /api/analyze after the user chooses a quick run.
        csv_assets = getattr(csv_provider, "assets", {})
        csv_symbols = set(csv_assets) if isinstance(csv_assets, dict) else set()
        examples_by_mode = {}
        for source in modes:
            choices = examples(source["id"])
            if source["id"] == "csv":
                choices = [
                    item for item in choices
                    if {position["symbol"] for position in item["config"]["positions"]} <= csv_symbols
                ]
            examples_by_mode[source["id"]] = [
                {**item, "config": fresh_preset(item["config"])} for item in choices
            ]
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
        return jsonify(version=VERSION, data_modes=modes, default_config=fresh_preset(default),
                       demo_config=fresh_preset(DEMO_CONFIG),
                       examples=examples_by_mode[mode], examples_by_mode=examples_by_mode,
                       portfolios=portfolios,
                       csrf_token=session["csrf_token"], demo_end_month=DEMO_END_MONTH,
                       limits={"assets": MAX_POSITIONS, "paths": 10000, "portfolios": 20,
                               "horizon_years": MAX_HORIZON_YEARS,
                               "return_cells": app.config["MAX_SIMULATION_CELLS"]},
                       risk_free_auto=app.config["FRED_ENABLED"],
                       fred_enabled=app.config["FRED_ENABLED"],
                       production=app.config["PRODUCTION"], csv_enabled=csv_enabled,
                       fred_configured=app.config["FRED_ENABLED"] and bool(app.config["FRED_API_KEY"]))

    @app.get("/api/search")
    def search():
        query = request.args.get("q", "").strip()
        if not 1 <= len(query) <= 80:
            raise ConfigError("Search using 1 to 80 characters of a ticker or name.")
        provider = provider_for_mode(request.args.get("mode", "demo"))
        with provider_slot():
            return jsonify(results=provider.search(query), warnings=[])

    def analyze_request():
        if not request.is_json:
            raise ConfigError("Send a JSON portfolio configuration.")
        payload = request.get_json()
        config, _ = validate_payload(payload)
        if config.paths * config.horizon_months * len(config.positions) > app.config["MAX_SIMULATION_CELLS"]:
            allowed = app.config["MAX_SIMULATION_CELLS"] // (config.horizon_months * len(config.positions))
            raise ConfigError(f"This server allows at most {allowed:,} paths for this portfolio and horizon. Reduce the path count or the number of positions.")
        if not analysis_slot.acquire(blocking=False):
            raise TooManyRequests("Another calculation is running. Please try again in a moment.", retry_after=3)
        try:
            try:
                return service.analyze(payload)
            except (DataError, ConfigError, DurationError):
                raise
            except (ValueError, FloatingPointError) as exc:
                raise ConfigError(f"The calculation could not be completed: {exc}") from exc
        finally:
            analysis_slot.release()

    @app.post("/api/analyze")
    def analyze():
        result = analyze_request()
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
        if not app.config["FRED_ENABLED"]:
            return jsonify(error="Historical Treasury rates are disabled on this installation.", available=False), 503
        with provider_slot():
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
        if not app.config["FRED_ENABLED"]:
            return jsonify(error="Historical Treasury rates are disabled on this installation.", available=False), 503
        with provider_slot():
            return jsonify(fred.rate_history(years=int(years), end=request.args.get("end")))

    @app.post("/api/export")
    def export_csv():
        result = analyze_request()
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
