"""The public entry point bounds request resources and trusts only explicit proxies."""

import pytest
from waitress.adjustments import Adjustments

from serve import server_options


def test_local_server_binds_loopback_and_does_not_trust_proxy_headers():
    options = server_options({})
    assert options["host"] == "127.0.0.1"
    assert options["port"] == 5000
    assert "trusted_proxy" not in options
    settings = Adjustments(**options)
    assert settings.clear_untrusted_proxy_headers
    assert settings.max_request_body_size == 65536
    assert settings.max_request_header_size == 16384
    assert settings.threads == 4
    assert settings.connection_limit == 64


def test_production_uses_platform_port_and_explicit_one_proxy_boundary():
    options = server_options({"APP_ENV": "production", "PORT": "10001", "TRUSTED_PROXY": "*"})
    settings = Adjustments(**options)
    assert options["host"] == "0.0.0.0"
    assert options["port"] == 10001
    assert settings.trusted_proxy_count == 1
    assert settings.trusted_proxy_headers == {"x-forwarded-for", "x-forwarded-proto"}
    assert "x-forwarded-host" not in settings.trusted_proxy_headers


@pytest.mark.parametrize("port", ["0", "65536", "hello", "5000.5"])
def test_bad_port_fails_at_startup(port):
    with pytest.raises(ValueError, match="PORT"):
        server_options({"PORT": port})


def test_invalid_proxy_count_fails_instead_of_trusting_arbitrary_hops():
    with pytest.raises(ValueError, match="TRUSTED_PROXY_COUNT"):
        server_options({"TRUSTED_PROXY": "127.0.0.1", "TRUSTED_PROXY_COUNT": "100"})
