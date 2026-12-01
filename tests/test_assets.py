"""Self-hosted chart assets negotiate compression without changing the script."""

import gzip

from flask import Flask

from assets import serve_plotly_bundle


def test_chart_bundle_compression_and_conditional_revalidation():
    app = Flask(__name__)
    app.add_url_rule("/bundle.js", view_func=serve_plotly_bundle)
    client = app.test_client()
    plain = client.get("/bundle.js")
    zipped = client.get("/bundle.js", headers={"Accept-Encoding": "gzip"})
    assert plain.status_code == zipped.status_code == 200
    assert gzip.decompress(zipped.data) == plain.data
    assert len(zipped.data) < len(plain.data) / 2
    assert zipped.headers["Content-Encoding"] == "gzip"
    assert "Accept-Encoding" in zipped.headers["Vary"]
    assert plain.headers["ETag"] != zipped.headers["ETag"]
    cached = client.get("/bundle.js", headers={
        "Accept-Encoding": "gzip", "If-None-Match": zipped.headers["ETag"],
    })
    assert cached.status_code == 304
    assert not cached.data
    refused = client.get("/bundle.js", headers={"Accept-Encoding": "gzip;q=0, identity;q=1"})
    assert "Content-Encoding" not in refused.headers
    assert refused.data == plain.data
