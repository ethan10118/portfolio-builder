"""Serve one application process with bounded Waitress threads and connections."""

import os


def _integer(environ, name, default, minimum, maximum):
    try:
        value = int(environ.get(name, str(default)))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a whole number.") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return value


def server_options(environ=None):
    """Proxy trust is opt-in; never trust forwarded host or port headers."""
    environ = os.environ if environ is None else environ
    production = environ.get("APP_ENV", "development") == "production"
    options = {
        "host": environ.get("HOST", "0.0.0.0" if production else "127.0.0.1"),
        "port": _integer(environ, "PORT", 10000 if production else 5000, 1, 65535),
        "threads": 4,
        "connection_limit": 64,
        "backlog": 64,
        "channel_timeout": 30,
        "cleanup_interval": 5,
        "max_request_body_size": 64 * 1024,
        "max_request_header_size": 16 * 1024,
        "clear_untrusted_proxy_headers": True,
        "ident": "PortfolioBuilder",
    }
    proxy = environ.get("TRUSTED_PROXY", "").strip()
    if proxy:
        # '*' is appropriate only behind isolated, trusted ingress such as the
        # Render web-service proxy. It is not a safe public bare-server default.
        options.update(
            trusted_proxy=proxy,
            trusted_proxy_count=_integer(environ, "TRUSTED_PROXY_COUNT", 1, 1, 3),
            trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"},
        )
    return options


def main():
    from dotenv import load_dotenv
    from pathlib import Path

    if os.environ.get("APP_ENV", "development") != "production":
        load_dotenv(Path(__file__).resolve().parent / ".env")
    # Avoid a BLAS thread pool per request. Set these before importing NumPy.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    from waitress import serve
    from app import create_app

    serve(create_app(), **server_options())


if __name__ == "__main__":
    main()
