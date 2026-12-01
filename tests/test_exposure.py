"""Exposure totals preserve undisclosed weight and never invent constituents."""

import pytest

from engine.exposure import build_exposure
from engine.portfolio import Position


def fund(**changes):
    result = {
        "instrument_type": "ETF", "name": "Example fund", "asset_class": "equity",
        "equity_fraction": 1.0, "sector_basis": "equity", "sector_weights": {},
        "holdings": [], "as_of": "2024-12-31", "source": "Test fixture", "warnings": [],
    }
    result.update(changes)
    return result


def test_partial_holdings_are_weighted_without_renormalization():
    report = build_exposure([Position("FUND", 0.5), Position("UNKNOWN", 0.5)], {
        "FUND": fund(holdings=[{"symbol": "AAA", "name": "Company A", "weight": 0.07}]),
    })
    assert report["companies"][0]["weight"] == pytest.approx(0.035)
    assert report["company_coverage"] == pytest.approx(0.035)
    assert report["funds"][0]["coverage"] == 0.07
    assert report["funds"][0]["as_of"] == "2024-12-31"


def test_same_security_combines_direct_and_fund_exposure_without_merging_share_classes():
    report = build_exposure([Position("AAA", 0.2), Position("FUND", 0.8)], {
        "AAA": {"instrument_type": "EQUITY", "sector": "Technology"},
        "FUND": fund(holdings=[
            {"symbol": "AAA", "weight": 0.1},
            {"symbol": "AAA.B", "weight": 0.1},
        ]),
    })
    names = {row["symbol"]: row for row in report["companies"]}
    assert set(names) == {"AAA", "AAA.B"}
    assert names["AAA"]["weight"] == pytest.approx(0.28)
    assert names["AAA"]["direct_weight"] == pytest.approx(0.2)
    assert names["AAA"]["indirect_weight"] == pytest.approx(0.08)
    assert names["AAA"]["sources"] == ["AAA", "FUND"]


def test_equity_sector_basis_scales_by_equity_fraction_and_ignores_duplicate_holdings_path():
    report = build_exposure([Position("BALANCED", 1)], {
        "BALANCED": fund(equity_fraction=0.6, sector_weights={"Technology": 0.5},
                         holdings=[{"symbol": "AAA", "weight": 0.2, "sector": "Technology"}]),
    })
    assert report["sectors"] == [{"sector": "Technology", "weight": 0.3}]
    assert report["sector_coverage"] == pytest.approx(0.3)
    assert report["equity_weight"] == pytest.approx(0.6)
    assert report["company_coverage"] == pytest.approx(0.2)


def test_whole_fund_sector_basis_is_not_multiplied_by_equity_fraction_twice():
    report = build_exposure([Position("BALANCED", 1)], {
        "BALANCED": fund(equity_fraction=0.6, sector_basis="whole_fund", sector_weights={"Technology": 0.3}),
    })
    assert report["sector_coverage"] == pytest.approx(0.3)


def test_unknown_equity_fraction_disables_equity_denominator_but_preserves_known_sectors():
    report = build_exposure([Position("AAA", 0.4), Position("FUND", 0.6)], {
        "AAA": {"instrument_type": "EQUITY", "sector": "Technology"},
        "FUND": fund(equity_fraction=None, sector_weights={"Financials": 0.5}),
    })
    assert report["equity_weight"] is None
    assert report["sector_coverage"] == pytest.approx(0.4)
    assert report["warnings"]


@pytest.mark.parametrize("holdings", [
    [{"symbol": "AAA", "weight": 0.1}, {"symbol": "AAA", "weight": 0.2}],
    [{"symbol": "AAA", "weight": 0.8}, {"symbol": "BBB", "weight": 0.3}],
    [{"symbol": "AAA", "weight": float("nan")}],
])
def test_invalid_fund_holdings_are_omitted_as_a_snapshot(holdings):
    report = build_exposure([Position("FUND", 1)], {"FUND": fund(holdings=holdings)})
    assert report["companies"] == []
    assert report["company_coverage"] == 0
    assert report["funds"][0]["coverage"] == 0
    assert report["warnings"]


def test_invalid_sector_snapshot_and_missing_stock_sector_remain_unknown():
    report = build_exposure([Position("FUND", 0.5), Position("AAA", 0.5)], {
        "FUND": fund(sector_weights={"Technology": 0.8, "Financials": 0.8}),
        "AAA": {"instrument_type": "EQUITY"},
    })
    assert report["sector_coverage"] == 0
    assert report["equity_weight"] == 1
    assert report["company_coverage"] == 0.5
    assert report["warnings"]


def test_malformed_partial_fund_profile_does_not_break_other_valid_positions():
    report = build_exposure([Position("FUND", 0.5), Position("AAA", 0.5)], {
        "FUND": fund(sector_weights=[{"Technology": 0.5}], holdings="unavailable"),
        "AAA": {"instrument_type": "EQUITY", "sector": "Technology"},
    })
    assert report["company_coverage"] == 0.5
    assert report["sector_coverage"] == 0.5
    assert report["warnings"]