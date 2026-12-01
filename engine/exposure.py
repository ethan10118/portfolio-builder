"""Aggregate only disclosed equity exposure, without filling unknown holdings."""

from collections import defaultdict
import math


def _fraction(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= 1 and math.isfinite(value) else None


def build_exposure(positions, profiles):
    """Return whole-portfolio weights; never scale partial holdings to 100%.

    Symbols identify listed securities. Different share classes are deliberately
    left separate because we do not have a verified issuer-identity mapping.
    """
    sectors = defaultdict(float)
    companies = {}
    funds, allocation, warnings = [], [], []
    equity_weight = 0.0
    equity_known = True

    def add_company(symbol, name, weight, parent, direct=False, sector=None):
        company = companies.setdefault(symbol, {
            "symbol": symbol, "name": name or symbol, "weight": 0.0,
            "direct_weight": 0.0, "indirect_weight": 0.0,
            "sources": [], "sector": sector,
        })
        company["weight"] += weight
        company["direct_weight" if direct else "indirect_weight"] += weight
        company["sources"].append(parent)
        if sector and not company["sector"]:
            company["sector"] = sector

    for position in positions:
        symbol, weight = position.symbol, position.weight
        profile = profiles.get(symbol, {})
        if not isinstance(profile, dict):
            warnings.append(f"{symbol}: malformed exposure snapshot omitted.")
            profile = {}
        name = profile.get("name") or symbol
        asset_class = profile.get("asset_class", "unknown")
        allocation.append({"symbol": symbol, "name": name, "weight": weight,
                           "asset_class": asset_class})
        messages = profile.get("warnings", [])
        if isinstance(messages, list):
            warnings.extend(message for message in messages if isinstance(message, str))
        is_stock = profile.get("instrument_type") == "EQUITY"
        fraction = 1.0 if is_stock else _fraction(profile.get("equity_fraction"))
        if fraction is None:
            equity_known = False
        else:
            equity_weight += weight * fraction

        if is_stock:
            sector = profile.get("sector")
            if sector:
                sectors[sector] += weight
            add_company(symbol, name, weight, symbol, direct=True, sector=sector)
            continue

        # Fund sector reports and top holdings serve separate purposes. Adding
        # both into sector totals would count the same investment twice.
        reported_sectors = profile.get("sector_weights") or {}
        if not isinstance(reported_sectors, dict):
            warnings.append(f"{symbol}: invalid sector snapshot omitted.")
            reported_sectors = {}
        basis = profile.get("sector_basis", "unknown")
        valid_sectors = all(_fraction(v) is not None for v in reported_sectors.values())
        sector_sum = sum(reported_sectors.values()) if valid_sectors else 0
        valid_sectors = valid_sectors and sector_sum <= 1 + 1e-8
        scale = fraction if basis == "equity" else (1.0 if basis == "whole_fund" else None)
        if (basis == "whole_fund" and fraction is not None
                and sector_sum > fraction + 1e-8):
            valid_sectors = False
        if reported_sectors and valid_sectors and scale is not None:
            for sector, share in reported_sectors.items():
                sectors[sector] += weight * scale * share
        elif reported_sectors:
            warnings.append(f"{symbol}: sector figures omitted because their denominator or weights are unverified.")

        holdings = profile.get("holdings") or []
        if not isinstance(holdings, list):
            warnings.append(f"{symbol}: invalid holdings snapshot omitted.")
            holdings = []
        holdings = [{**h, "symbol": h["symbol"].strip().upper()}
                    if isinstance(h, dict) and isinstance(h.get("symbol"), str) else h
                    for h in holdings]
        valid_holdings = all(
            isinstance(h, dict) and isinstance(h.get("symbol"), str)
            and h["symbol"].strip() and _fraction(h.get("weight")) is not None
            for h in holdings
        )
        holding_sum = sum(h["weight"] for h in holdings) if valid_holdings else 0
        identifiers = [h["symbol"] for h in holdings] if valid_holdings else []
        valid_holdings = (valid_holdings and holding_sum <= 1 + 1e-8
                          and len(identifiers) == len(set(identifiers)))
        if fraction is not None and holding_sum > fraction + 1e-8:
            valid_holdings = False
        if not valid_holdings:
            warnings.append(f"{symbol}: invalid or duplicate holdings omitted; no weights were inferred.")
            holdings, holding_sum = [], 0.0
        for holding in holdings:
            add_company(holding["symbol"], holding.get("name"),
                        weight * holding["weight"], symbol,
                        sector=holding.get("sector"))
        if profile.get("instrument_type") == "ETF":
            funds.append({
                "symbol": symbol, "name": name, "holdings": holdings,
                "coverage": holding_sum, "as_of": profile.get("as_of"),
                "retrieved_at": profile.get("retrieved_at"),
                "source": profile.get("source", "Unavailable"),
                "warnings": profile.get("warnings", []),
            })

    company_list = sorted(companies.values(), key=lambda c: (-c["weight"], c["symbol"]))
    sector_list = [{"sector": k, "weight": v}
                   for k, v in sorted(sectors.items(), key=lambda kv: -kv[1])]
    return {
        "allocation": allocation, "sectors": sector_list,
        "sector_coverage": sum(sectors.values()),
        "equity_weight": equity_weight if equity_known else None,
        "companies": company_list,
        "company_coverage": sum(c["weight"] for c in company_list),
        "funds": funds, "warnings": list(dict.fromkeys(warnings)),
        "identity_note": "Exact listed-security symbols; share classes and cross-listings are not merged.",
        "snapshot_note": "Current exposure snapshots are not historical ETF constituents.",
    }