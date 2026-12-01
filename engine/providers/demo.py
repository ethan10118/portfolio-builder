"""Fixed synthetic dataset for demonstrating behavior without a network."""

from pathlib import Path

from engine.providers.csv import CSVProvider


DEMO_END_MONTH = "2026-10"
DEMO_WARNING = "Synthetic demo data: prices, fund holdings, and sectors are invented fixtures, not market observations."


# Search labels identify the real tickers used by the fixtures. They do not turn
# the invented prices or fund holdings into real observations. Keep this list
# limited to symbols actually present in data/demo/assets.json.
DEMO_SEARCH_NAMES = {
    "AAPL": ("Apple", ("Apple Inc",)),
    "MSFT": ("Microsoft", ("Microsoft Corporation",)),
    "GOOGL": ("Alphabet Class A", ("Alphabet", "Google")),
    "JPM": ("JPMorgan Chase", ("JP Morgan", "J.P. Morgan", "Chase", "JPMorgan Chase & Co")),
    "VTI": ("Vanguard Total Stock Market ETF", ("Vanguard US equity", "US total stock market")),
    "VXUS": ("Vanguard Total International Stock ETF", ("Vanguard international equity", "International stocks")),
    "IEF": ("iShares 7-10 Year Treasury Bond ETF", ("Nominal Treasuries", "US Treasury bonds")),
    "TIP": ("iShares TIPS Bond ETF", ("TIPS", "Treasury inflation-protected securities", "Inflation-linked bonds")),
    "SPY": ("SPDR S&P 500 ETF Trust", ("S&P 500", "Standard and Poor's 500", "Large-cap stocks")),
}


def _search_key(text):
    """Ignore punctuation/spaces so JP Morgan and J.P. Morgan both match."""
    return "".join(character for character in text.casefold() if character.isalnum())


class DemoProvider(CSVProvider):
    def __init__(self):
        super().__init__(Path(__file__).resolve().parents[2] / "data" / "demo")

    def search(self, query: str) -> list[dict]:
        """Match ticker, fixture description, or familiar company/fund name."""
        # The parent validates the query and preserves existing ticker and
        # generic fixture-name matches. Aliases are demo-only, not a substitute
        # for Yahoo search or a user's declared CSV instrument names.
        matching_symbols = {result["symbol"] for result in super().search(query)}
        key = _search_key(query)
        if key:
            for symbol, (name, aliases) in DEMO_SEARCH_NAMES.items():
                if any(key in _search_key(label) for label in (name, *aliases)):
                    matching_symbols.add(symbol)

        results = []
        for result in super().search(""):
            symbol = result["symbol"]
            if symbol not in matching_symbols:
                continue
            if symbol in DEMO_SEARCH_NAMES:
                name = DEMO_SEARCH_NAMES[symbol][0]
                result["name"] = f"Synthetic demo: {name} ({symbol})"
            results.append(result)
        return results
