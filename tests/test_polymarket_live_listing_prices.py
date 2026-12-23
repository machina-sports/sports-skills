"""An open market of a listing is priced from its order book now: Gamma's copy of a price can be minutes old."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from sports_skills import markets, polymarket
from sports_skills.markets import _connector as markets_connector
from sports_skills.polymarket import _connector as connector

LISTED_AT = "2026-12-23T04:41:27.123456Z"


def _market(ident, **fields):
    """Dallas at Golden State on Dec 22, 2026, listed at 75 and 76 cents while the book was at 77 and 78."""
    return {
        "id": ident,
        "question": f"Mavericks vs. Warriors {ident}",
        "active": True,
        "closed": False,
        "acceptingOrders": True,
        "enableOrderBook": True,
        "outcomes": '["Mavericks", "Warriors"]',
        "outcomePrices": '["0.755", "0.245"]',
        "clobTokenIds": json.dumps([f"{ident}1", f"{ident}2"]),
        "bestBid": 0.75,
        "bestAsk": 0.76,
        "updatedAt": LISTED_AT,
        **fields,
    }


@pytest.fixture
def venue(monkeypatch):
    """Gamma lists ``listed``; the books' touches are ``touches`` ({token: (bid, ask)}), or the read fails."""
    state = {"listed": [_market("7")], "touches": {"71": ("0.77", "0.78")}, "asked": [], "fails": None}

    def fetch(url, limiter, body=None, timeout=30):
        if url.endswith("/prices"):
            state["asked"].append((json.loads(body), timeout))
            if isinstance(state["fails"], Exception):
                raise state["fails"]
            if state["fails"] is not None:
                return state["fails"], None
            sides = {token: dict(zip(("BUY", "SELL"), touch)) for token, touch in state["touches"].items()}
            return json.dumps(sides).encode(), None
        assert "gamma-api" in url, url
        event = {"id": "9", "slug": "nba-dal-gsw-2026-12-22", "title": "Mavericks vs. Warriors", "active": True, "closed": False}
        event.update(startTime="2026-12-23T03:30:00Z", updatedAt=LISTED_AT, markets=state["listed"])
        if "/sports" in url:
            reply = [{"sport": "nba", "series": "1"}]
        elif "/events/" in url:
            reply = event
        elif "/events" in url:
            reply = [event]
        else:
            reply = state["listed"][0] if "/markets/" in url else state["listed"]
        return json.dumps(reply).encode(), None

    monkeypatch.setattr(connector, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(connector, "_live_http_fetch", fetch)
    return state


def _prices(market):
    return [(o["price"], o.get("buy_price")) for o in market["outcomes"]]


def _age(market):
    return datetime.now(timezone.utc) - datetime.fromisoformat(market["price_at"].replace("Z", "+00:00"))


LISTINGS = {
    "search_markets": lambda: polymarket.search_markets(sport="nba")["data"]["markets"][0],
    "get_sports_markets": lambda: polymarket.get_sports_markets()["data"]["markets"][0],
    "get_sports_events": lambda: polymarket.get_sports_events(sport="nba")["data"]["events"][0]["markets"][0],
    "get_market_details": lambda: polymarket.get_market_details(market_id="7")["data"],
    "get_event_details": lambda: polymarket.get_event_details(event_id="9")["data"]["markets"][0],
    "get_esports_events": lambda: polymarket.get_esports_events()["data"]["events"][0]["markets"][0],
    "get_todays_events": lambda: polymarket.get_todays_events(sport="nba", date="2026-12-23")["data"]["events"][0]["markets"][0],
    "get_todays_events compact": lambda: polymarket.get_todays_events(sport="nba", date="2026-12-23", compact=True)["data"]["events"][0]["markets"][0],
}


@pytest.mark.parametrize("read", LISTINGS.values(), ids=LISTINGS)
def test_every_listing_gives_the_books_price_and_when_it_was_read(venue, read):
    market = read()
    assert _prices(market) == [(0.775, 0.78), (0.225, 0.23)]
    assert timedelta(0) <= _age(market) + timedelta(seconds=1) < timedelta(seconds=30)
    # One request for both sides of the first outcome's book, which is the other outcome's too.
    (asked, timeout), = venue["asked"]
    assert asked == [{"token_id": "71", "side": "BUY"}, {"token_id": "71", "side": "SELL"}]
    assert timeout <= 3


@pytest.mark.parametrize(
    "failure", [TimeoutError("timed out"), b'{"error": "busy"}', b"<html>", b"[]", b'{"71": null}', b'{"71": {"BUY": "x", "SELL": "2"}}']
)
def test_a_failed_read_leaves_the_listed_price_with_its_own_time(venue, failure):
    venue["fails"] = failure
    result = polymarket.search_markets(sport="nba")
    market, = result["data"]["markets"]
    assert result["status"] is True
    assert _prices(market) == [(0.755, 0.76), (0.245, 0.25)]
    assert market["price_at"] == LISTED_AT


def test_a_refused_read_is_a_failed_read(venue, monkeypatch):
    listing = connector._live_http_fetch

    def refuse(url, limiter, body=None, timeout=30):
        return (None, {"error": True, "status_code": 429, "message": "slow down"}) if body else listing(url, limiter)

    monkeypatch.setattr(connector, "_live_http_fetch", refuse)
    market, = polymarket.search_markets(sport="nba")["data"]["markets"]
    assert (_prices(market), market["price_at"]) == ([(0.755, 0.76), (0.245, 0.25)], LISTED_AT)


@pytest.mark.parametrize(
    "touches",
    [
        {"71": ("0.77", "1")},  # nobody sells the first outcome
        {"71": ("0", "0.78")},  # nobody sells the other one
        {"71": ("0.60", "0.78")},  # too far apart
        {"71": ("0", "1")},  # nobody buys or sells
        {},  # no order book
    ],
)
def test_a_book_without_a_price_to_buy_at_gives_none(venue, touches):
    venue["touches"] = touches
    market, = polymarket.search_markets(sport="nba")["data"]["markets"]
    assert _prices(market) == [(0.755, None), (0.245, None)]
    # The middle price is still the listing's, so its time is too.
    assert market["price_at"] == LISTED_AT


@pytest.mark.parametrize("touch, middle", [(("0.99", "1"), 0.995), (("0", "0.01"), 0.005), (("0.999", "1"), 0.9995)])
def test_a_line_already_decided_shows_the_books_price_though_nobody_sells(venue, touch, middle):
    """Late in a 3-1 game "Ducks -1.5" kept its listed 44 cents for minutes, with 99 cents bid and no seller."""
    venue["touches"] = {"71": touch}
    market, = polymarket.search_markets(sport="nba")["data"]["markets"]
    assert _prices(market) == [(middle, None), (round(1 - middle, 4), None)]
    assert _age(market) < timedelta(seconds=30)


def test_a_closed_market_and_one_of_three_outcomes_are_not_read(venue):
    three = {"outcomes": '["A", "B", "C"]', "outcomePrices": '["0.5", "0.3", "0.2"]', "clobTokenIds": '["81", "82", "83"]'}
    venue["listed"] = [_market("7", closed=True), _market("8", **three)]
    listed = polymarket.get_sports_markets()["data"]["markets"]
    assert venue["asked"] == []
    assert [market["price_at"] for market in listed] == [LISTED_AT] * 2


def test_a_long_listing_is_read_in_parts_and_has_a_limit(venue):
    venue["listed"] = [_market(str(1000 + n)) for n in range(1100)]
    venue["touches"] = {f"{1000 + n}1": ("0.77", "0.78") for n in range(1100)}
    event, = polymarket.get_sports_events(sport="nba")["data"]["events"]
    assert sorted(len(asked) for asked, _timeout in venue["asked"]) == [500] * 4
    live = [_prices(market)[0] == (0.775, 0.78) for market in event["markets"]]
    assert live == [True] * 1000 + [False] * 100
    assert all((market["price_at"] == LISTED_AT) is not now for market, now in zip(event["markets"], live))


def test_a_search_across_venues_says_when_polymarkets_price_was_read(venue, monkeypatch):
    for name in ("kalshi", "prophetx", "novig", "gemini"):
        monkeypatch.setattr(markets_connector, f"_search_{name}", lambda *args, **kwargs: [])
    row, = markets.search_entity(query="Warriors", sport="nba")["data"]["polymarket"]
    assert ([o["price"] for o in row["outcomes"]], row["price_kind"]) == ([0.78, 0.23], "book_ask")
    assert _age(row) < timedelta(seconds=30)


def test_a_days_games_and_a_comparison_list_the_books_prices_too(venue):
    row, = markets_connector._search_polymarket("Warriors", "nba")
    assert [o["price"] for o in row["outcomes"]] == [0.775, 0.225]
    assert _age(row) < timedelta(seconds=30)


def test_a_reply_that_keeps_trickling_does_not_hold_up_the_listing(venue, monkeypatch):
    listing = connector._live_http_fetch
    done = threading.Event()

    def trickle(url, limiter, body=None, timeout=30):
        if body:
            done.wait(10)
        return listing(url, limiter, body, timeout)

    monkeypatch.setattr(connector, "_live_http_fetch", trickle)
    monkeypatch.setattr(connector, "_BOOKS_WAIT", 0.2)
    started = time.monotonic()
    market, = polymarket.search_markets(sport="nba")["data"]["markets"]
    took = time.monotonic() - started
    done.set()
    assert took < 5
    assert (_prices(market), market["price_at"]) == ([(0.755, 0.76), (0.245, 0.25)], LISTED_AT)
