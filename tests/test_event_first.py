import pytest
from scripts import event_first as ef
from scripts.repair_cases import matrix
from scripts.repair_event import repair


def test_registry(monkeypatch):
    for case in matrix():
        doc = repair(**case)["document"]
        league = doc["league"]
        source = doc["source_market"]
        source["url"] = "https://polymarket.com/event/fixture"
        people = doc["machina_sports_schema"]["event_view"].get("participants")
        first = people[0]["name"] if people else None
        listing = dict(venue=source["venue"], event_id=source["event_id"], url=source["url"], title=first or "race")
        monkeypatch.setattr(
            ef.market_live,
            "discover",
            lambda *a, **kw: dict(data=[listing], series=[], coverage="listings", checked_at="now"),
        )
        monkeypatch.setattr(ef.market_live, "resolve", lambda url: dict(context=dict(data=doc)))
        result = ef.find(league, "2026-10-11", first)
        assert result["status"] == "candidate", league
        assert not result["settlement_verified"] and not result["paid"]
        assert ef.find(league, "2026-10-12", first)["events"] == []
        if not people:
            assert not ef.find(league, "2026-10-11", "race")["events"]
        listing["event_id"] = "wrong"
        assert not ef.find(league, "2026-10-11", first)["events"]


def test_unsupported():
    with pytest.raises(ValueError):
        ef.find("invented", "2026-01-01", "Lakers")
    assert "lakers" in ef.names("nba", "Los Angeles Lakers")


def test_pages(monkeypatch):
    def discover(*args, **kw):
        assert kw["cursor"] == "50" and kw["series"] == "nba"
        return dict(
            data=[dict(title="Lakers")] * 13,
            checked_at="now",
            coverage="listings",
            series=[dict(venue="polymarket", code="nba", next_cursor="100")],
        )

    monkeypatch.setattr(ef.market_live, "discover", discover)
    result = ef.find("nba", "2026-10-11", "Lakers", venue="polymarket", series="nba", cursor="50")
    assert result["next_skip"] == 12 and result["rejected"] == 12
    assert result["pages"][0]["cursor"] == "100" and result["truncated"]
