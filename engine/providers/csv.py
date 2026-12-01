"""Local CSV provider with an explicit total-return and metadata contract."""

from copy import deepcopy
from datetime import date, datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from engine.data import AssetHistory, AssetInfo, DataError, US_EXCHANGES, normalize_symbols


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


class CSVProvider:
    """Read SYMBOL.csv and assets.json from a configured local directory.

    CSV columns are date (YYYY-MM-DD), adjusted_close (positive numeric).
    assets.json is {"schema_version": 1, "assets": {"SYMBOL": {...}}}.
    Each asset declares symbol, name, currency, exchange, instrument_type,
    source, retrieved_at (ISO timestamp), and adjustment='total_return_adjusted'.
    Prices must already incorporate dividends and splits; this provider cannot
    infer adjustment correctness from a column name.
    """

    def __init__(self, directory: str | Path):
        self.directory = Path(directory).resolve()
        try:
            document = json.loads(
                (self.directory / "assets.json").read_text(encoding="utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
        except (OSError, ValueError) as exc:
            raise DataError("CSV mode requires a valid assets.json in the configured data directory.") from exc
        if (not isinstance(document, dict) or type(document.get("schema_version")) is not int
                or document.get("schema_version") != 1):
            raise DataError("assets.json must declare schema_version 1.")
        self.assets = document.get("assets")
        if not isinstance(self.assets, dict) or not self.assets:
            raise DataError("assets.json must contain a non-empty assets object.")
        normalize_symbols(list(self.assets))
        for symbol, meta in self.assets.items():
            if symbol != symbol.strip().upper():
                raise DataError("CSV metadata tickers must be uppercase.")
            self._validate_metadata(symbol, meta)

    @staticmethod
    def _validate_metadata(symbol, meta):
        if not isinstance(meta, dict) or meta.get("symbol") != symbol:
            raise DataError(f"{symbol}: metadata must confirm the ticker.")
        for key in ("name", "source", "retrieved_at"):
            if not isinstance(meta.get(key), str) or not meta[key].strip():
                raise DataError(f"{symbol}: metadata requires {key}.")
        if meta.get("adjustment") != "total_return_adjusted":
            raise DataError(f"{symbol}: declare adjustment='total_return_adjusted'; raw close is unsupported.")
        if "synthetic" in meta and type(meta["synthetic"]) is not bool:
            raise DataError(f"{symbol}: synthetic must be true or false when declared.")
        if meta.get("currency") != "USD":
            raise DataError(f"{symbol}: only USD-denominated assets are supported.")
        if not isinstance(meta.get("instrument_type"), str) or meta["instrument_type"] not in {"EQUITY", "ETF"}:
            raise DataError(f"{symbol}: only stocks and ETFs are supported.")
        if not isinstance(meta.get("exchange"), str) or meta["exchange"] not in US_EXCHANGES:
            raise DataError(f"{symbol}: unsupported or unknown US exchange.")
        try:
            retrieved = datetime.fromisoformat(meta["retrieved_at"])
            if retrieved.tzinfo is None:
                raise ValueError("timezone missing")
        except ValueError as exc:
            raise DataError(f"{symbol}: retrieved_at must be an ISO timestamp with timezone.") from exc

    def _metadata(self, symbol):
        symbol = normalize_symbols([symbol])[0]
        if symbol not in self.assets:
            raise DataError(f"{symbol}: no CSV data is configured for this asset.")
        return symbol, self.assets[symbol]

    def fetch(self, symbol: str, start: date, end: date) -> AssetHistory:
        symbol, meta = self._metadata(symbol)
        csv_path = (self.directory / f"{symbol}.csv").resolve()
        if csv_path.parent != self.directory:
            raise DataError("CSV file must remain inside the configured directory.")
        try:
            frame = pd.read_csv(csv_path, dtype={"date": str})
        except (OSError, ValueError, pd.errors.ParserError) as exc:
            raise DataError(f"{symbol}: could not read its local CSV file.") from exc
        if frame.empty or not {"date", "adjusted_close"} <= set(frame.columns):
            raise DataError(f"{symbol}: CSV needs date and adjusted_close columns and at least one row.")
        try:
            if not frame["date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").fillna(False).all():
                raise ValueError("date format")
            dates = pd.DatetimeIndex(pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="raise"))
            prices = pd.to_numeric(frame["adjusted_close"], errors="raise").to_numpy(dtype=float)
        except (ValueError, TypeError) as exc:
            raise DataError(f"{symbol}: invalid CSV dates or numeric prices.") from exc
        if dates.has_duplicates or dates.hasnans:
            raise DataError(f"{symbol}: duplicate or invalid CSV dates.")
        if not np.isfinite(prices).all() or (prices <= 0).any():
            raise DataError(f"{symbol}: all CSV prices must be positive and finite.")
        series = pd.Series(prices, index=dates, name=symbol).sort_index()
        series = series.loc[(series.index >= pd.Timestamp(start)) & (series.index < pd.Timestamp(end))]
        info = AssetInfo(
            symbol=symbol, name=meta["name"], currency=meta["currency"],
            instrument_type=meta["instrument_type"], exchange=meta["exchange"],
            source=meta["source"], retrieved_at=datetime.fromisoformat(meta["retrieved_at"]),
            adjustment="Provider-declared dividend- and split-adjusted total-return series",
            synthetic=meta.get("synthetic", False),
        )
        return AssetHistory(info, series)

    def search(self, query: str) -> list[dict]:
        if not isinstance(query, str) or len(query) > 80:
            raise DataError("Search must be text of at most 80 characters.")
        term = query.strip().casefold()
        return [
            {key: meta[key] for key in ("symbol", "name", "instrument_type", "exchange", "currency")}
            for symbol, meta in self.assets.items()
            if not term or term in symbol.casefold() or term in meta["name"].casefold()
        ][:20]

    def profile(self, symbol: str) -> dict:
        symbol, meta = self._metadata(symbol)
        result = {
            key: deepcopy(meta[key])
            for key in ("symbol", "name", "instrument_type", "exchange", "currency", "source", "retrieved_at")
        }
        result.update({
            "asset_class": meta.get("asset_class", "equity" if meta["instrument_type"] == "EQUITY" else "unknown"),
            "sector": meta.get("sector") if meta["instrument_type"] == "EQUITY" else None,
            "equity_fraction": meta.get("equity_fraction", 1.0 if meta["instrument_type"] == "EQUITY" else None),
            "sector_basis": meta.get("sector_basis", "unknown"),
            "sector_weights": deepcopy(meta.get("sector_weights", {})),
            "holdings": deepcopy(meta.get("holdings", [])),
            "as_of": meta.get("as_of"),
            "warnings": list(meta.get("warnings", [])),
        })
        return result