import sqlite3
from datetime import timedelta

import pytest
from scripts import market_watch as w

NOW = w.stamp("2026-12-16T04:00:00Z")
BOOK = {"ticker": "TEST", "orderbook": {"yes": [[42, 2]], "no": [[55, 2]]}}
ROW = dict(sport="nba", league="nba", event="match", venue="kalshi", identifier="TEST", fee_multiplier=1)


@pytest.mark.parametrize("scope", w.SCOPES)
def test_forward_only(scope):
    db = w.ledger(":memory:")
    row = dict(ROW, sport=scope[0], league=scope[1])
    assert w.observe(db, row, BOOK, NOW) == "baseline"
    assert w.observe(db, row, BOOK, NOW) == "cached"
    assert w.rankings(db)[0]["marked"] == 0
    later = NOW + timedelta(minutes=1)
    assert w.observe(db, row, dict(BOOK, orderbook={"yes": [[48, 2]], "no": [[49, 2]]}), later) == "price_up"
    baseline, price = w.rankings(db)
    assert baseline["mean_markout"] < 0
    assert price["resolved"] == 0
    result = dict(row, source="venue:1", resolved_at=later.isoformat(), payout=1)
    with pytest.raises(ValueError):
        w.settle(db, result, later)
    end = later + timedelta(minutes=1)
    result["resolved_at"] = end.isoformat()
    w.settle(db, result, end)
    assert 0.5 < w.rankings(db)[0]["mean_settled"] < 0.55
    assert w.observe(db, row, BOOK, end) == "settled"
    with pytest.raises(sqlite3.IntegrityError):
        w.settle(db, result, end)


@pytest.mark.parametrize("kind", ["injury", "score", "lineup", "news"])
def test_trigger(kind):
    db = w.ledger(":memory:")
    row = dict(ROW, fee_multiplier=None, trigger=dict(kind=kind, event="match", source="feed:1", at=NOW.isoformat()))
    assert w.observe(db, row, BOOK, NOW) == kind
    assert w.observe(db, row, BOOK, NOW + timedelta(seconds=60)) == "quiet"
    assert w.rankings(db)[0]["mean_markout"] is None
    with pytest.raises(ValueError):
        w.observe(db, dict(row, event="other"), BOOK, NOW + timedelta(seconds=180))


def test_expired_book():
    row = dict(ROW, venue="polymarket", identifier="1")
    book = dict(token_id="1", timestamp=(NOW.timestamp() - 61) * 1000, bids=[], asks=[])
    assert w.observe(w.ledger(":memory:"), row, book, NOW) == "no_bid"


def test_fee_requires_exact_series(monkeypatch):
    data = dict(ticker="NBA", fee_type="quadratic", fee_multiplier=1)
    monkeypatch.setattr(w.kalshi, "get_series", lambda **kwargs: dict(status=True, data=data))
    assert w.series_multiplier("NBA") == 1
    assert w.series_multiplier("NFL") is None
    data["fee_type"] = "unknown"
    assert w.series_multiplier("NBA") is None
