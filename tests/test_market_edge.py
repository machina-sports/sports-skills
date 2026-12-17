from datetime import timedelta

import pytest
from scripts import market_edge as edge

START = edge.stamp("2026-12-15T13:00:00Z")
NOW = START + timedelta(seconds=120)
ROW = {
    "venue": "kalshi",
    "identifier": "KXGAME",
    "ask": 0.40,
    "depth": 150,
    "fee_per_contract": 0.017,
    "fair_prob": 0.425,
    "start_time": "2026-12-15T20:00:00Z",
    "fetched_at": START.isoformat(),
    "initial_bid": 0.39,
}
BOOK = {
    "ticker": "KXGAME",
    "orderbook": {"yes_dollars": [["0.3900", "150"], ["0.25", "999"]], "no_dollars": [["0.61", "1200"]]},
}


def test_spread_and_both_fees_are_not_bid_movement():
    result = edge.measure(ROW, BOOK, NOW, 1, 100, START)
    assert result["reference_gap"] == 0.008 and not result["survives_one_cent"]
    assert result["bid_change"] == 0
    assert result["net_per_contract"] == pytest.approx(0.39 - 0.417 - result["exit_fee"])
    assert result["exit_fee"] > 0


@pytest.mark.parametrize(
    "changes,book,when,fee,why",
    [
        ({"depth": 99}, BOOK, NOW, 1, "insufficient_depth"),
        ({"ask": float("nan")}, BOOK, NOW, 1, "invalid_entry"),
        ({}, BOOK, NOW, None, "unknown_fee"),
        ({}, BOOK, START + timedelta(seconds=20), 1, "inside_cache_window"),
        ({}, BOOK, START + timedelta(hours=8), 1, "outside_pregame_window"),
        ({"fetched_at": "2026-12-15T12:55:00Z"}, BOOK, NOW, 1, "stale_entry"),
        ({}, {**BOOK, "ticker": "OTHER"}, NOW, 1, "no_fresh_bid"),
        ({}, {**BOOK, "orderbook": {"yes": [[40, 25], [39, 800]]}}, NOW, 1, "insufficient_depth"),
    ],
)
def test_skips_are_explicit(changes, book, when, fee, why):
    assert edge.measure({**ROW, **changes}, book, when, fee, 100, START) == {"skip": why}


def test_polymarket_requires_a_new_stamped_bid():
    row = {**ROW, "venue": "polymarket", "identifier": "123"}
    book = {
        "token_id": "123",
        "bids": [{"price": 0.32, "size": 200}, {"price": 0.44, "size": 110}],
        "timestamp": START.timestamp() * 1000,
    }
    assert edge.measure(row, book, NOW, None, 100, START)["skip"] == "unchanged_observation"
    book["timestamp"] = NOW.timestamp() * 1000
    assert edge.measure(row, book, NOW, None, 100, START)["bid_change"] == 0.05


def test_capture_keeps_partial_coverage(monkeypatch):
    monkeypatch.setattr(
        edge.markets,
        "scan_ev",
        lambda **kw: {
            "status": True,
            "data": {"games_priced": 1, "opportunities": [], "warnings": ["missing venue"], "skipped": []},
        },
    )
    result = edge.capture("nba", "2026-12-15")
    assert result["warnings"] == ["missing venue"] and result["signals"] == []
    assert edge.grade(result, 100)["results"] == []
