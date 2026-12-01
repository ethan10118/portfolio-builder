"""Environment settings for the local app and its single-process deployment."""

from datetime import timedelta
import os
from pathlib import Path
import re
import secrets

from dotenv import load_dotenv

from engine.portfolio import MAX_RETURN_CELLS


def _flag(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    if value.lower() in {"1", "true"}:
        return True
    if value.lower() in {"0", "false"}:
        return False
    raise RuntimeError(f"{name} must be 1 or 0.")


def _local_secret(directory):
    """Keep local browser workspaces readable across application restarts."""
    path = directory / "session.key"
    try:
        with path.open("x") as file:
            file.write(secrets.token_hex(32))
        path.chmod(0o600)
    except FileExistsError:
        pass
    return path.read_text().strip()


def _trusted_hosts(raw, render_hostname=None):
    if isinstance(raw, str):
        hosts = [host.strip().lower() for host in raw.split(",") if host.strip()]
    elif isinstance(raw, (list, tuple)):
        hosts = list(raw)
    elif raw is None:
        hosts = []
    else:
        raise RuntimeError("TRUSTED_HOSTS must contain comma-separated hostnames.")
    if render_hostname:
        hosts.append(render_hostname.strip().lower())
    for host in hosts:
        if (not isinstance(host, str) or len(host) > 253 or
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host) or
                ".." in host):
            raise RuntimeError("TRUSTED_HOSTS must contain exact hostnames without schemes, ports or wildcards.")
    return list(dict.fromkeys(hosts))


def app_settings(root, overrides=None):
    """Resolve settings before constructing Flask or creating any database."""
    overrides = dict(overrides or {})
    environment = overrides.get("APP_ENV", os.getenv("APP_ENV", "development"))
    # A deployment is configured by its host, not an accidentally uploaded .env.
    if environment != "production":
        load_dotenv(root / ".env")
        environment = overrides.get("APP_ENV", os.getenv("APP_ENV", "development"))
    if environment not in {"development", "production"}:
        raise RuntimeError("APP_ENV must be development or production.")
    production = environment == "production"
    instance = overrides.get("INSTANCE_PATH", os.getenv("INSTANCE_PATH"))
    if production and not instance:
        raise RuntimeError("Production requires INSTANCE_PATH on a persistent writable disk.")
    directory = Path(instance) if instance else root / "instance"
    if not directory.is_absolute():
        raise RuntimeError("INSTANCE_PATH must be an absolute path.")

    settings = {
        "APP_ENV": environment,
        "PRODUCTION": production,
        "INSTANCE_PATH": str(directory),
        "SECRET_KEY": os.getenv("SECRET_KEY"),
        "DATABASE": str(directory / "portfolio_builder.sqlite3"),
        "CSV_DIRECTORY": os.getenv("CSV_DIRECTORY", str(root / "data" / "user")),
        "LIVE_DATA_ENABLED": _flag("LIVE_DATA_ENABLED", not production),
        "FRED_ENABLED": _flag("FRED_ENABLED", not production),
        "FRED_CACHE_ENABLED": _flag("FRED_CACHE_ENABLED", False),
        "FRED_API_KEY": os.getenv("FRED_API_KEY"),
        "RATE_LIMIT_ENABLED": _flag("RATE_LIMIT_ENABLED", production),
        "MAX_SIMULATION_CELLS": os.getenv("MAX_SIMULATION_CELLS", 12_000_000 if production else MAX_RETURN_CELLS),
        "TRUSTED_HOSTS": os.getenv("TRUSTED_HOSTS"),
        "DEBUG": False,
        "TEMPLATES_AUTO_RELOAD": not production,
        "SESSION_COOKIE_NAME": "portfolio_builder_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": _flag("COOKIE_SECURE", production),
        "PERMANENT_SESSION_LIFETIME": timedelta(days=180),
        "MAX_CONTENT_LENGTH": 64 * 1024,
        "MAX_FORM_MEMORY_SIZE": 16 * 1024,
        "MAX_FORM_PARTS": 10,
    }
    settings.update(overrides)
    # Derive these from APP_ENV; a caller cannot accidentally disable them.
    settings["PRODUCTION"] = production
    settings["INSTANCE_PATH"] = str(directory)
    settings["TRUSTED_HOSTS"] = _trusted_hosts(settings.get("TRUSTED_HOSTS"), os.getenv("RENDER_EXTERNAL_HOSTNAME")) or None
    if production:
        if not isinstance(settings["SECRET_KEY"], str) or len(settings["SECRET_KEY"]) < 32:
            raise RuntimeError("Production requires SECRET_KEY containing at least 32 characters; generate a random secret.")
        if not settings["TRUSTED_HOSTS"]:
            raise RuntimeError("Production requires TRUSTED_HOSTS or RENDER_EXTERNAL_HOSTNAME.")
        if not settings["SESSION_COOKIE_SECURE"]:
            raise RuntimeError("Production requires secure session cookies (COOKIE_SECURE=1).")
        if settings.get("DEBUG"):
            raise RuntimeError("DEBUG cannot be enabled in production.")
        settings["TEMPLATES_AUTO_RELOAD"] = False
    cells = settings["MAX_SIMULATION_CELLS"]
    try:
        if isinstance(cells, bool) or isinstance(cells, float):
            raise ValueError
        cells = int(cells)
    except (TypeError, ValueError):
        raise RuntimeError("MAX_SIMULATION_CELLS must be an integer.") from None
    if not 960_000 <= cells <= MAX_RETURN_CELLS:
        raise RuntimeError(f"MAX_SIMULATION_CELLS must be from 960000 to {MAX_RETURN_CELLS}.")
    settings["MAX_SIMULATION_CELLS"] = cells
    directory.mkdir(parents=True, exist_ok=True)
    if not settings["SECRET_KEY"]:
        settings["SECRET_KEY"] = _local_secret(directory)
    return settings
