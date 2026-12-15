"""Offline replay of trimmed public event responses captured on 2026-12-15."""

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest
from scripts import market_live as live

from sports_skills.markets._connector import SCOREBOARD_SPORTS


@pytest.fixture
def feeds(monkeypatch):
    fixture = json.loads((Path(__file__).parent / "fixtures/venue-links.json").read_text())
    poly, kalshi = fixture["polymarket"], fixture["kalshi"]
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 12, 15, tzinfo=timezone.utc)
    monkeypatch.setattr(live, "datetime", clock)

    def gamma(path, **kwargs):
        assert path in ("/sports", "/events")
        return [poly["sport"]] if path == "/sports" else [poly]

    def result(**data):
        return {"status": True, "data": data}

    monkeypatch.setattr(live, "_gamma_request", gamma)
    monkeypatch.setattr(live.kalshi, "get_series_list", lambda **kw: result(series=[fixture["series"]]))
    monkeypatch.setattr(live.kalshi, "get_events", lambda **kw: result(events=[kalshi]))
    monkeypatch.setattr(live.kalshi, "get_event", lambda **kw: result(event=kalshi, markets=[]))
    monkeypatch.setattr(live, "_request", lambda path, **kw: {"milestones": [fixture["milestone"]]})
    return fixture


def test_every_sdk_route_has_a_catalog_strategy():
    assert set(live.CODES) == set(live.LEAGUES) | live.TOURS["golf"] | live.TOURS["tennis"] | SCOREBOARD_SPORTS | {
        "gleague",
        "f1",
    }
    assert {live._module(key) for key in live.CODES} | live.DYNAMIC == set(live.MODULES)


@pytest.mark.parametrize("key", sorted(live.CODES))
def test_static_catalog_round_trip(feeds, key):
    poly, kalshi = live.CODES[key]
    if poly or key == "gleague":
        feeds["polymarket"]["sport"].update(
            sport=poly or "nba-g-league", name="NBA G League" if key == "gleague" else key
        )
        venue = "polymarket"
    else:
        venue = "kalshi"
        feeds["series"]["ticker"] = kalshi
        event = feeds["kalshi"]
        event["series_ticker"] = kalshi
        event["event_ticker"] = event["event_ticker"].replace("KXEPLGAME", kalshi)
        for m in event["markets"]:
            m.update(event_ticker=event["event_ticker"], ticker=m["ticker"].replace("KXEPLGAME", kalshi))
    (listing,) = live.discover(key, venue=venue)["data"]
    assert live.resolve(listing["url"])["data"]["league"] == key


@pytest.mark.parametrize(
    "code,tag,sport",
    [("cricbbl", "517", "cricket"), ("lol", "64", "esports"), ("vbcl", "102883", "volleyball"), ("ufc", "279", "mma")],
)
def test_dynamic_sports(feeds, code, tag, sport):
    feeds["polymarket"]["sport"].update(sport=code, tags="1," + tag)
    (event,) = live.discover(sport, league=code)["data"]
    assert live.resolve(event["url"])["data"]["module"] == sport
    assert live.discover(sport, league="other")["coverage"] == "no_series"


def test_athletics_and_no_false_g_league(feeds):
    assert live._classify("kalshi", dict(ticker="KXTFWORLDRECORD", tags=["Other"]))["module"] == "xctf"
    assert live._classify("kalshi", dict(ticker="KXGLGGAME", tags=["Lacrosse"])) is None
    assert (
        live._classify("kalshi", dict(ticker="KXBBINTLGAME", title="International Friendly Game", tags=["Basketball"]))
        is None
    )
    assert live.discover("gleague")["coverage"] == "no_series"


def test_kalshi_milestone_over_occurrence(feeds):
    (listing,) = live.discover("football", league="epl")["data"]
    from scripts.repair_event import repair

    capture = {}
    result = live.resolve(listing["url"], capture=capture)
    data = result["context"]["data"]
    assert repair(**capture)["document"] == data
    assert data["start_time"] == feeds["milestone"]["start_date"] != "2026-12-19T15:30:00Z"
    assert data["league"] == "premier-league"
    assert listing["event_ticker"] == listing["event_id"]
    assert all(m["id"] == m["ticker"] and m["status"] == "active" for m in listing["markets"])
    assert data["home_team"] == "Brentford"
    assert set(data["source_market"]["contracts"]) == {"home", "away", "draw"}
    assert data["machina_sports_schema"]["rights"]["prototype_only"]
    feeds["milestone"]["details"]["status"] = "scheduled"
    assert live.resolve(listing["url"])["context"]
    feeds["milestone"]["details"]["home_team_id"] = "wrong"
    assert live.resolve(listing["url"])["context"] is None


def test_tennis_link_and_explicit_child_selection(feeds):
    (listing,) = live.discover("tennis")["data"]
    slug = feeds["polymarket"]["slug"]
    url = "https://polymarket.com/sports/atp/" + slug + "/" + listing["markets"][0]["slug"]
    result = live.resolve(url + "?utm_source=fixture")
    assert result["data"]["markets"] == listing["markets"]
    assert listing["slug"] == slug and listing["markets"][0]["status"] == "active"
    assert len(result["context"]["data"]["machina_sports_schema"]["event_view"]["players"]) == 2
    with pytest.raises(ValueError):
        live.resolve(url.replace("/atp/", "/wta/"))
    with pytest.raises(ValueError):
        live.resolve(listing["url"] + "/different-contract")
    feeds["polymarket"].pop("startTime")
    assert live.resolve(listing["url"])["context"] is None
    feeds["polymarket"]["markets"][0]["closed"] = True
    assert live.discover("atp")["coverage"] == "no_open_contracts_in_batch"
    with pytest.raises(ValueError):
        live.resolve(listing["url"])


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.invalid/event/slug",
        "http://kalshi.com/markets/abc/game/abc-x",
        "https://user@polymarket.com/event/slug",
        "https://polymarket.com/event/a%2Fb",
        "https://polymarket.com/event/slug?outcome=yes",
        "https://kalshi.com/markets/kxeplgame/soccer/kxnbagame-other",
        "https://polymarket.com:444/event/slug",
        "https://polymarket.com/event/slug#other",
        "https://poly\nmarket.com/event/slug",
    ],
)
def test_refuse_invalid_urls_before_io(monkeypatch, url):
    monkeypatch.setattr(live, "_gamma_request", lambda *a, **kw: pytest.fail("unexpected request"))
    monkeypatch.setattr(live.kalshi, "get_event", lambda **kw: pytest.fail("unexpected request"))
    with pytest.raises(ValueError):
        live.resolve(url)


def test_partial_failure_is_reported(feeds, monkeypatch):
    monkeypatch.setattr(live, "_gamma_request", lambda *a, **kw: {"error": True, "message": "offline"})
    result = live.discover("epl")
    assert result["coverage"] == "partial" and result["data"]
    assert result["errors"] == {"polymarket": "offline"}
    assert not live.discover("atp")["status"]


def test_catalog_and_event_cursor_are_scoped_to_one_series(feeds, monkeypatch):
    catalog = live.discover("tennis", catalog_only=True)
    assert [row["code"] for row in catalog["series"]] == ["atp"]
    first = live.discover("atp", limit=1)
    assert first["series"][0]["next_cursor"] == "1"
    with pytest.raises(ValueError):
        live.discover("tennis", cursor="1")
    request = Mock(wraps=live._gamma_request)
    monkeypatch.setattr(live, "_gamma_request", request)
    live.discover("tennis", venue="polymarket", series="atp", cursor="1", limit=1)
    assert request.call_args.kwargs["params"]["offset"] == 1
    assert request.call_args.kwargs["params"]["series_id"] == feeds["polymarket"]["sport"]["series"]


def test_kalshi_no_schedulable_milestone_preserves_listing(feeds, monkeypatch):
    (event,) = live.discover("epl")["data"]
    monkeypatch.setattr(live, "_request", lambda *a, **kw: {"milestones": []})
    result = live.resolve(event["url"])
    assert result["data"] == event
    assert result["context"] is None and "milestone" in result["context_error"]


def test_expired_contract_or_ended_game_cannot_look_open(feeds):
    event = feeds["polymarket"]
    event["markets"][0]["endDate"] = "2026-12-01T00:00:00Z"
    assert not live.discover("atp")["data"]
    event["live"] = True
    assert live.discover("atp")["data"]
    event["ended"] = True
    assert not live.discover("atp")["data"]
    for market in feeds["kalshi"]["markets"]:
        market["close_time"] = "2026-12-01T00:00:00Z"
    assert not live.discover("epl")["data"]
