"""Run against a disposable loopback mongod with SPORTS_TEST_MONGO_PORT set."""

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from scripts import market_mongo as m

NOW = datetime.now(timezone.utc).replace(microsecond=0)
BOOK = {"ticker": "KXTEST", "orderbook": {"yes": [[42, 2]], "no": [[55, 2]]}}
ROW = dict(sport="nba", league="nba", event="match", venue="kalshi", identifier="KXTEST", fee_multiplier=1)


@pytest.fixture
def store():
    if not os.getenv("SPORTS_TEST_MONGO_PORT"):
        pytest.skip("requires a disposable local MongoDB")
    from pymongo import MongoClient

    with MongoClient(
        "127.0.0.1", int(os.environ["SPORTS_TEST_MONGO_PORT"]), directConnection=True, serverSelectionTimeoutMS=3000
    ) as client:
        db = client["sports_test_" + uuid4().hex]
        try:
            db.document.insert_one({"name": "worldcup:market-snapshot"})
            c = db[m.COLLECTION]
            m.indexes(c)
            yield c
            assert db.document.count_documents({}) == 1
        finally:
            client.drop_database(db.name)


@pytest.mark.parametrize("scope", m.watch.SCOPES)
def test_identity(scope):
    item = m.identity(dict(ROW, sport=scope[0], league=scope[1]))
    assert item["event_urn"].startswith("urn:machina:provider-scoped:event:")
    assert item["event_urn"] != m.identity(dict(ROW, venue="polymarket", identifier="12"))["event_urn"]


def test_all_scopes(store, monkeypatch):
    def discover(sport, league, **kwargs):
        key = "KX" + str(m.watch.SCOPES.index((sport, league)))
        return dict(
            data=[dict(venue="kalshi", event_id=key, markets=[dict(ticker=key)])],
            coverage="listings",
            errors={},
            next_offset=None,
        )

    monkeypatch.setattr(m.watch.market_live, "discover", discover)
    monkeypatch.setattr(m.watch, "fetch", lambda r, _: (r, dict(BOOK, ticker=r["identifier"])))
    for minute in range(15):
        assert m.cycle(store, NOW + timedelta(minutes=minute))["baseline"] == 5
    for name in ("sports:coverage", "sports:event", "sports:market", m.SNAPSHOT, m.PREDICTION):
        assert store.count_documents({"name": name}) == len(m.watch.SCOPES)
    assert store.index_information()["expire_snapshots_90d"]["partialFilterExpression"] == {"name": m.SNAPSHOT}
    assert m.rankings(store, "nba")[0]["mean_settled"] is None


def test_forward_only(store, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(m, "flush", lambda *args: None)
        assert m.observe(store, ROW, BOOK, NOW) == "baseline"
    assert m.observe(store, ROW, BOOK, NOW) == "cached"
    assert store.count_documents({"name": m.PREDICTION}) == 1
    later = NOW + timedelta(minutes=1)
    with pytest.raises(ValueError):
        m.observe(store, dict(ROW, event="wrong"), BOOK, later)
    assert m.observe(store, ROW, BOOK, later) == "quiet"
    report = m.rankings(store, "nba")[0]
    local = m.watch.ledger(":memory:")
    for ts in (NOW, later):
        m.watch.observe(local, ROW, BOOK, ts)
    assert report["mean_markout"] == pytest.approx(m.watch.rankings(local)[0]["mean_markout"])
    assert report["resolved"] == 0
    end = later + timedelta(minutes=1)
    result = dict(ROW, payout=1, source="venue:1", resolved_at=end.isoformat())
    for bad in (dict(result, event="wrong"), dict(result, payout=True), dict(result, resolved_at=NOW.isoformat())):
        with pytest.raises(ValueError):
            m.settle(store, bad, end)
    m.settle(store, result, end)
    with pytest.raises(ValueError):
        m.settle(store, dict(result, payout=0), end)
    assert m.observe(store, ROW, BOOK, end) == "settled"
    store.delete_many({"name": m.SNAPSHOT})
    report = m.rankings(store, "nba")[0]
    m.watch.settle(local, result, end)
    assert report["resolved"] == 1
    assert report["mean_settled"] == pytest.approx(m.watch.rankings(local)[0]["mean_settled"])


def test_trigger_and_retry(store, monkeypatch):
    row = dict(ROW, trigger=dict(kind="lineup", event="match", source="feed:1", at=NOW.isoformat(), text="private"))
    m.observe(store, ROW, BOOK, NOW - timedelta(minutes=2))
    m.trigger(store, row, NOW)
    assert "text" not in store.find_one({"name": "sports:signal"})["trigger"]
    with pytest.raises(ValueError):
        m.trigger(store, row, NOW + timedelta(minutes=3))
    monkeypatch.setattr(m.watch, "sweep", lambda _: [dict(sport="nba", league="nba", coverage="listings", errors=[])])
    monkeypatch.setattr(m.watch, "contracts", lambda _: [])
    monkeypatch.setattr(m.watch, "fetch", lambda *_: (ROW, BOOK))
    assert m.cycle(store, NOW)["lineup"] == 1
    assert m.cycle(store, NOW) == {"already_claimed": 1}
    assert store.find_one({"name": m.PREDICTION, "signal": "lineup"})["source"] == "feed:1"
