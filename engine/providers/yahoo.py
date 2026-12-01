"""Yahoo data access, with conservative handling of incomplete fund metadata."""

from datetime import date, datetime, timezone
import math
import re

from engine.data import AssetHistory, AssetInfo, DataError, UnsupportedAssetError, normalize_symbols


# Translate provider-specific venue codes into our internal vocabulary.
EXCHANGES = {
    "NYQ": "NYSE",
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "ASE": "NYSE_AMERICAN",
    "PCX": "NYSE_ARCA",
    "BTS": "CBOE_BZX",
    "BATS": "CBOE_BZX",
}

# Instrument identities, not duration assumptions. Verified against the issuer
# product pages on 2026-11-24; fresh provider metadata must still confirm an ETF.
VERIFIED_BOND_FUNDS = {
    "IEF": ("nominal_treasury", "https://www.ishares.com/us/products/239456/ishares-7-10-year-treasury-bond-etf-ief"),
    "TIP": ("tips", "https://www.ishares.com/us/products/239467/ishares-tips-bond-etf"),
}


def _fraction(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and 0 <= value <= 1 else None


def _reject_known_leverage(symbol, name):
    # This catches explicitly named products; it is not an exhaustive audit of
    # every ETF's strategy. Eligibility still needs a user's product review.
    if re.search(r"\b(?:inverse|leveraged|ultrapro)\b|\b[2345]x\b|\bProShares\s+Ultra(?:Short)?\b", name, re.I):
        raise UnsupportedAssetError(f"{symbol}: explicitly leveraged or inverse products are outside this version's scope.")


class YahooProvider:
    # Each call constructs its own ticker; independent symbols can be fetched
    # together. The service caps this opt-in at three outstanding requests.
    parallel_requests = 3

    def fetch(self, symbol: str, start: date, end: date) -> AssetHistory:
        symbol = normalize_symbols([symbol])[0]
        # Keep the import here so offline engine tests need no Yahoo connection.
        import yfinance as yf

        try:
            ticker = yf.Ticker(symbol)
            history = ticker.history(
                start=start.isoformat(),
                end=end.isoformat(),
                interval="1d",
                auto_adjust=True,
                actions=False,
                repair=False,
                keepna=True,
                raise_errors=True,
                timeout=15,
            )
            if history.empty or "Close" not in history:
                raise DataError(f"{symbol}: no usable adjusted prices returned.")
            meta = ticker.get_history_metadata()
        except DataError:
            raise
        except Exception as exc:
            raise DataError(
                f"{symbol}: Yahoo retrieval failed. Check the ticker, network, or provider rate limit; "
                "try again later or use CSV mode."
            ) from exc

        # Yahoo's adjusted Close incorporates corporate-action adjustments.
        # Do not add dividends to these returns again.
        returned_symbol = meta.get("symbol", "")
        if returned_symbol != symbol:
            raise DataError(f"{symbol}: Yahoo did not confirm the requested ticker.")

        name = meta.get("longName") or meta.get("shortName") or symbol
        if meta.get("instrumentType") == "ETF":
            _reject_known_leverage(symbol, name)

        info = AssetInfo(
            symbol=returned_symbol,
            name=name,
            currency=meta.get("currency", ""),
            instrument_type=meta.get("instrumentType", ""),
            exchange=EXCHANGES.get(meta.get("exchangeName"), "UNKNOWN"),
            source="Yahoo Finance via yfinance",
            retrieved_at=datetime.now(timezone.utc),
        )
        return AssetHistory(info=info, prices=history["Close"])

    def search(self, query: str) -> list[dict]:
        """Search eligible US listings; final currency/history checks happen later."""
        import yfinance as yf

        if not isinstance(query, str) or len(query) > 80:
            raise DataError("Search must be text of at most 80 characters.")
        query = query.strip()
        if not query:
            return []
        try:
            quotes = yf.Search(
                query, max_results=12, news_count=0, lists_count=0,
                recommended=0, timeout=10, raise_errors=True,
            ).quotes
        except Exception as exc:
            raise DataError("Yahoo search is unavailable. Try an exact ticker later or use demo/CSV mode.") from exc
        results = []
        seen = set()
        for quote in quotes:
            if not isinstance(quote, dict):
                continue
            try:
                symbol = normalize_symbols([quote.get("symbol")])[0]
            except DataError:
                continue
            kind = quote.get("quoteType", "")
            exchange = EXCHANGES.get(quote.get("exchange"), "UNKNOWN")
            if kind not in {"EQUITY", "ETF"} or exchange == "UNKNOWN" or symbol in seen:
                continue
            name = quote.get("longname") or quote.get("shortname") or symbol
            if kind == "ETF":
                try:
                    _reject_known_leverage(symbol, name)
                except DataError:
                    continue
            seen.add(symbol)
            results.append({
                "symbol": symbol, "name": name, "instrument_type": kind,
                "exchange": exchange, "currency": quote.get("currency"),
            })
        return results

    def profile(self, symbol: str) -> dict:
        """Return current metadata, with unknown snapshot dates left unknown.

        Yahoo fund sector percentages do not carry a denominator contract in
        this adapter. They are deliberately excluded from combined sectors.
        Holdings are the reported top positions, never a reconstructed fund.
        """
        import yfinance as yf

        symbol = normalize_symbols([symbol])[0]
        ticker = yf.Ticker(symbol)
        try:
            # yfinance 0.2.66 does not expose a timeout on get_info/funds_data.
            # Its underlying JSON requests have a finite 30-second timeout;
            # several requests/retries may occur, so this is not a total deadline.
            info = ticker.get_info()
        except Exception as exc:
            raise DataError(f"{symbol}: Yahoo profile is unavailable; portfolio return calculations can still run.") from exc
        if not isinstance(info, dict) or info.get("symbol") != symbol:
            raise DataError(f"{symbol}: Yahoo did not confirm the requested profile ticker.")
        kind = info.get("quoteType", "")
        if kind not in {"EQUITY", "ETF"}:
            raise DataError(f"{symbol}: unsupported profile instrument type.")
        name = info.get("longName") or info.get("shortName") or symbol
        if kind == "ETF":
            _reject_known_leverage(symbol, name)
        result = {
            "symbol": symbol, "name": name, "instrument_type": kind,
            "currency": info.get("currency", ""),
            "exchange": EXCHANGES.get(info.get("exchange"), "UNKNOWN"),
            "asset_class": "equity" if kind == "EQUITY" else "unknown",
            "sector": info.get("sector") if kind == "EQUITY" else None,
            "equity_fraction": 1.0 if kind == "EQUITY" else None,
            "sector_basis": "unknown", "sector_weights": {}, "holdings": [],
            "as_of": None, "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "source": "Yahoo Finance via yfinance", "warnings": [],
        }
        if kind == "EQUITY":
            if not result["sector"]:
                result["warnings"].append("Direct stock sector is unavailable.")
            return result
        if symbol in VERIFIED_BOND_FUNDS:
            result["asset_class"], result["classification_source"] = VERIFIED_BOND_FUNDS[symbol]
        result["warnings"].extend([
            "Fund holdings are a partial snapshot; the provider supplies no verified as-of date here.",
            "Fund sector percentages are omitted because their denominator is not verified.",
        ])
        try:
            funds = ticker.get_funds_data()
            classes = funds.asset_classes
            result["equity_fraction"] = _fraction(classes.get("stockPosition"))
            bond_fraction = _fraction(classes.get("bondPosition"))
            if result["asset_class"] == "unknown":
                if result["equity_fraction"] is not None and result["equity_fraction"] > .9:
                    result["asset_class"] = "equity"
                elif bond_fraction is not None and bond_fraction > .9:
                    result["asset_class"] = "bond"
            frame = funds.top_holdings
            seen = set()
            for holding_symbol, row in frame.iterrows():
                weight = _fraction(row.get("Holding Percent"))
                if weight is None or weight == 0 or not isinstance(holding_symbol, str):
                    continue
                holding_symbol = holding_symbol.strip().upper()
                if not holding_symbol or holding_symbol in seen:
                    continue
                seen.add(holding_symbol)
                result["holdings"].append({
                    "symbol": holding_symbol, "name": str(row.get("Name") or holding_symbol),
                    "weight": weight, "sector": None,
                })
            if sum(h["weight"] for h in result["holdings"]) > 1 + 1e-8:
                result["holdings"] = []
                result["warnings"].append("Invalid fund holding percentages were rejected.")
        except Exception:
            result["holdings"] = []
            result["warnings"].append("Fund look-through data is unavailable from Yahoo.")
        return result
