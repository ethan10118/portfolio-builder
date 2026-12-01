"""Official FRED observations, with a public CSV path when no key is configured.

The provider returns quoted yields, not investment returns. Any conversion to
a cash-return proxy belongs to engine/risk_free.py and must retain that label.
"""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timezone
import io
import math
import os
import re

import requests

from engine.data import DataError


def _rate(name, tenor_months, yield_type="nominal"):
    return {"name": name, "units": "Percent per year", "frequency": "daily",
            "yield_type": yield_type, "tenor_months": tenor_months}


SERIES = {
    "DGS3MO": _rate("3-month nominal Treasury yield", 3),
    "DGS2": _rate("2-year nominal Treasury yield", 24),
    "DGS5": _rate("5-year nominal Treasury yield", 60),
    "DGS10": _rate("10-year nominal Treasury yield", 120),
    "DGS30": _rate("30-year nominal Treasury yield", 360),
    "DFII10": _rate("10-year real Treasury yield", 120, "real"),
    "CPIAUCSL": {"name": "Consumer Price Index, seasonally adjusted",
                 "units": "Index 1982-1984=100", "frequency": "monthly"},
}
NOMINAL_SERIES = ("DGS3MO", "DGS2", "DGS5", "DGS10", "DGS30")
REAL_SERIES = ("DFII10",)
CONTEXT_SERIES = ("DGS10", "DFII10", "CPIAUCSL")
API_URL = "https://api.stlouisfed.org/fred/series/observations"
CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
CACHE_TTL = 86400
MAX_ROWS = 8000
MAX_CSV_CHARACTERS = 2_000_000


def _years_before(day, years):
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        # February 29 has no same-day anniversary in a non-leap year.
        return day.replace(year=day.year - years, day=28)


def _date(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError("Date must use YYYY-MM-DD")
    return date.fromisoformat(text)


def _window(start=None, end=None, years=5):
    try:
        stop = _date(end) if end is not None else date.today()
        first = _date(start) if start is not None else _years_before(stop, years)
    except (TypeError, ValueError):
        raise DataError("FRED start/end dates must use valid YYYY-MM-DD dates.") from None
    if first < date(1900, 1, 1) or stop > date.today() or first > stop:
        raise DataError("FRED dates must be ordered, no earlier than 1900, and not in the future.")
    # The 15-year portfolio window also needs observations before its first
    # accrual date. Permit that buffer while bounding every provider request.
    if (stop - first).days > 366 * 20:
        raise DataError("A FRED request may span at most 20 years.")
    return first, stop


def _parse_observations(rows, first, stop, series_id):
    observations, missing_dates = [], []
    previous = None
    for row_number, (raw_date, raw_value) in enumerate(rows, start=1):
        if row_number > MAX_ROWS:
            raise ValueError("Too many observations")
        observed = _date(raw_date)
        if not first <= observed <= stop:
            raise ValueError("Observation outside requested dates")
        if previous is not None and observed <= previous:
            raise ValueError("Duplicate or unordered observations")
        previous = observed
        if not isinstance(raw_value, (str, int, float)) or isinstance(raw_value, bool):
            raise ValueError("Invalid observation value")
        if isinstance(raw_value, str) and raw_value.strip() in {"", "."}:
            missing_dates.append(observed.isoformat())
            continue  # Missing observations stay absent; no interpolation.
        value = float(raw_value)
        if not math.isfinite(value) or (series_id == "CPIAUCSL" and value <= 0):
            raise ValueError("Invalid observation value")
        observations.append({"date": observed.isoformat(), "value": value})
    if not observations:
        raise ValueError("No valid observations in the requested window")
    return observations, missing_dates


class FredProvider:
    def __init__(self, api_key=None, cache=None):
        key = api_key if api_key is not None else os.getenv("FRED_API_KEY", "")
        if not isinstance(key, str):
            raise DataError("FRED_API_KEY must be text when configured.")
        self.api_key = key.strip()
        self.cache = cache

    def _download(self, series_id, first, stop):
        """One request, one series: no retries, scraping, or stale fallback.

        FRED documents graph CSV exports at
        https://fred.stlouisfed.org/help/data/downloading/using-the-download-data-link
        The official fredgraph.csv URL and cosd/coed bounds were observed in a
        successful public download on 2026-11-30. It is not a versioned API
        contract; users may instead configure a key for the documented API.
        """
        if self.api_key:
            response = requests.get(
                API_URL,
                params={"api_key": self.api_key, "file_type": "json", "series_id": series_id,
                        "observation_start": first.isoformat(), "observation_end": stop.isoformat(),
                        "sort_order": "asc", "units": "lin", "limit": MAX_ROWS},
                timeout=(5, 15),
            )
            response.raise_for_status()
            payload = response.json()
            raw = payload["observations"]
            if not isinstance(raw, list) or len(raw) > MAX_ROWS:
                raise ValueError("Invalid API observations")
            if "count" in payload and payload["count"] != len(raw):
                raise ValueError("Truncated API observations")
            return _parse_observations(
                ((item["date"], item["value"]) for item in raw), first, stop, series_id,
            )

        response = requests.get(
            CSV_URL,
            params={"id": series_id, "cosd": first.isoformat(), "coed": stop.isoformat()},
            timeout=(5, 15),
        )
        response.raise_for_status()
        text = response.text
        if not isinstance(text, str) or len(text) > MAX_CSV_CHARACTERS:
            raise ValueError("Invalid or oversized CSV response")
        reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True)
        header = next(reader, None)
        if header not in (["observation_date", series_id], ["DATE", series_id]):
            raise ValueError("CSV did not confirm the requested series")
        return _parse_observations(reader, first, stop, series_id)

    def series(self, series_id: str, start: str | None = None, end: str | None = None) -> dict:
        """Fetch bounded raw observations; start/end are inclusive dates."""
        if not isinstance(series_id, str) or series_id not in SERIES:
            raise DataError("Unsupported FRED context series.")
        first, stop = _window(start, end)
        transport = "api_json" if self.api_key else "public_csv"
        key = f"fred-v2:{transport}:{series_id}:{first.isoformat()}:{stop.isoformat()}"
        if self.cache:
            cached = self.cache.get(key)
            if cached is not None:
                return cached
        try:
            observations, missing_dates = self._download(series_id, first, stop)
        except (requests.RequestException, KeyError, ValueError, TypeError, csv.Error):
            access = "configured API key/network" if self.api_key else "public CSV service/network"
            # Request exceptions can contain an API-key query string. Neither
            # the displayed exception nor its traceback repeats that string.
            raise DataError(f"FRED {series_id} is unavailable or returned invalid data. Check the {access} or try again later.") from None
        note = "Latest-vintage observations, not a point-in-time backtest input or an asset return."
        if series_id != "CPIAUCSL":
            note += " Yields are annualized percentages quoted on an investment basis, not effective annual or realized holding-period returns."
        result = {
            "series_id": series_id, **SERIES[series_id],
            "source": "Federal Reserve Bank of St. Louis (FRED)",
            "source_url": f"https://fred.stlouisfed.org/series/{series_id}",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "as_of": observations[-1]["date"], "observations": observations,
            "latest": observations[-1], "note": note,
            "requested_start": first.isoformat(), "requested_end": stop.isoformat(),
            "transport": transport, "missing_dates": missing_dates,
        }
        if self.cache:
            self.cache.set(key, result, ttl_seconds=CACHE_TTL)
        return result

    def _collect(self, identifiers, first=None, stop=None):
        result = {"available": False, "series": {}, "warnings": []}
        # Three bounded concurrent downloads keep a failed source from making
        # the six-series comparison wait through six sequential timeouts.
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {name: pool.submit(self.series, name, first, stop) for name in identifiers}
            for name, future in futures.items():
                try:
                    result["series"][name] = future.result()
                except DataError as exc:
                    result["warnings"].append(str(exc))
        result["available"] = bool(result["series"])
        return result

    def context(self) -> dict:
        """Preserve the nominal10y/real10y/CPI context and its partial-data schema."""
        return self._collect(CONTEXT_SERIES)

    def rate_history(self, years=15, end=None) -> dict:
        """Comparable daily nominal tenors and separately labeled real10y yields."""
        if type(years) is not int or not 1 <= years <= 15:
            raise DataError("Treasury rate history must span an integer from 1 to 15 years.")
        first, stop = _window(end=end, years=years)
        result = self._collect((*NOMINAL_SERIES, *REAL_SERIES), first.isoformat(), stop.isoformat())
        result.update({
            "years": years, "requested_start": first.isoformat(), "requested_end": stop.isoformat(),
            "nominal_series": list(NOMINAL_SERIES), "real_series": list(REAL_SERIES),
            "complete": len(result["series"]) == len(NOMINAL_SERIES) + len(REAL_SERIES),
            "note": "Daily annualized yields in percent, not bond returns. Real and nominal yields have different inflation definitions; missing observations are not filled.",
        })
        return result
