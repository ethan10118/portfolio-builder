"""Compress the large, self-hosted chart bundle once per server process."""

from functools import lru_cache
import gzip
import hashlib
import io
from pathlib import Path
import threading

from flask import request, send_file


_bundle_lock = threading.Lock()


@lru_cache(maxsize=1)
def _plotly_asset():
    import plotly

    path = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
    compressed = gzip.compress(path.read_bytes(), compresslevel=6, mtime=0)
    return path, compressed, hashlib.sha256(compressed).hexdigest()


def serve_plotly_bundle():
    # lru_cache alone can run a cold function concurrently. Coalesce the first
    # compression as well as retaining its result for later browser requests.
    with _bundle_lock:
        path, compressed, etag = _plotly_asset()
    if request.accept_encodings.best_match(["gzip", "identity"]) == "gzip":
        response = send_file(
            io.BytesIO(compressed), mimetype="text/javascript",
            download_name="plotly.min.js", conditional=True,
            etag=etag, max_age=86400,
        )
        response.headers["Content-Encoding"] = "gzip"
    else:
        response = send_file(path, mimetype="text/javascript", max_age=86400)
    response.vary.add("Accept-Encoding")
    return response
