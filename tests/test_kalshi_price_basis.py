"""Kalshi rows give each side's best bid as its price, and a buyer's price only when the book has one.

Kalshi is stubbed at its HTTP fetch, so the search, its price reading and the
markets rows all run as they do against the venue.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from sports_skills import markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as markets_connector


def _market(ticker, name, yes, no, **extra):
    """One open contract; a bid given as text is Kalshi's dollar form, a number its legacy cents."""
    market = {"ticker": ticker, "title": name, "status": "active", **extra}
    for side, bid in (("yes_bid", yes), ("no_bid", no)):
        if bid is None:
            continue
        market[f"{side}_dollars" if isinstance(bid, str) else side] = bid
    return market


@pytest.fixture
def venue(monkeypatch):
    """``venue[series]`` is the list of open events Kalshi answers for that series."""
    series = {}

    def fetch(url):
        name = parse_qs(urlsplit(url).query).get("series_ticker", [""])[0]
        return json.dumps({"events": series.get(name, []), "cursor": ""}).encode(), None

    monkeypatch.setattr(kalshi, "_http_fetch", fetch)
    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    return series


def _event(ticker, title, markets_):
    return {"event_ticker": ticker, "title": title, "markets": markets_}


def _rows(result):
    (event,) = result["data"]["kalshi"]
    return event["markets"]


def _prices(result):
    return [(m["ticker"].rsplit("-", 1)[-1], m["yes_price"], m.get("yes_ask"), m.get("no_ask")) for m in _rows(result)]


def test_an_award_with_tenths_of_a_cent_is_ranked_on_one_basis(venue):
    """A bid of 1.8 stayed a bid while a bid of 1 became an ask of 2, so 1 outranked 1.8."""
    venue["KXNHLHART"] = [
        _event(
            "KXNHLHART-27",
            "Hart Trophy",
            [
                _market("KXNHLHART-27-ULLMARK", "Linus Ullmark", "0.0100", "0.9800"),
                _market("KXNHLHART-27-KAPRIZOV", "Kirill Kaprizov", "0.0180", "0.9600"),
                _market("KXNHLHART-27-MCDAVID", "Connor McDavid", "0.9370", "0.0630"),
            ],
        )
    ]
    result = markets.get_season_odds(sport="nhl", market="mvp")
    assert _prices(result) == [("MCDAVID", 93.7, 93.7, 6.3), ("KAPRIZOV", 1.8, 4, 98.2), ("ULLMARK", 1, 2, 99)]
    assert "A price in cents is the market's chance in percent." in result["message"]


def test_a_wide_book_does_not_change_the_favorite(venue):
    """Colorado bid 20 against Edmonton's 19, yet Edmonton came first at 22 cents to Colorado's 21."""
    venue["KXNHLWEST"] = [
        _event(
            "KXNHLWEST-27",
            "Western Conference",
            [
                _market("KXNHLWEST-27-EDM", "Edmonton Oilers", 19, 78),
                _market("KXNHLWEST-27-COL", "Colorado Avalanche", 20, 79),
            ],
        )
    ]
    result = markets.get_season_odds(sport="nhl", market="west")
    assert _prices(result) == [("COL", 20, 21, 80), ("EDM", 19, 22, 81)]
    assert [m["no_price"] for m in _rows(result)] == [79, 78]


def test_no_buy_price_is_given_for_a_crossed_or_one_sided_book(venue):
    """Bids of 70 and 55 gave buy prices of 45 and 30, each below its own side's bid."""
    venue["KXNBAMVP"] = [
        _event(
            "KXNBAMVP-27",
            "MVP",
            [
                _market("KXNBAMVP-27-CROSSED", "Crossed", 70, 55),
                _market("KXNBAMVP-27-WIDE", "Wide", 3, 60),
                _market("KXNBAMVP-27-ONESIDED", "One sided", 35, None),
                _market("KXNBAMVP-27-LOCKED", "Locked", 60, 40),
            ],
        )
    ]
    rows = {m["ticker"].rsplit("-", 1)[-1]: m for m in _rows(markets.get_season_odds(sport="nba", market="mvp"))}
    assert [name for name in rows] == ["CROSSED", "LOCKED", "ONESIDED", "WIDE"]
    assert (rows["CROSSED"]["yes_price"], rows["CROSSED"]["no_price"]) == (70, 55)
    assert "yes_ask" not in rows["CROSSED"] and "no_ask" not in rows["CROSSED"]
    assert "yes_ask" not in rows["ONESIDED"] and "no_ask" not in rows["ONESIDED"]
    assert (rows["LOCKED"]["yes_ask"], rows["LOCKED"]["no_ask"]) == (60, 40)
    assert (rows["WIDE"]["yes_ask"], rows["WIDE"]["no_ask"]) == (40, 97)


@pytest.mark.parametrize(
    "yes, no",
    [
        (0, 50),
        (100, 40),
        (True, 35),
        (44, True),
        (43, 0),
        (44, 100),
        ("nan", "0.5000"),
        ("0.4000", "-0.1000"),
        ("1.2", "0.1"),
        (70, 55),
        ("0.5010", "0.5000"),
    ],
)
def test_a_bid_that_is_not_a_price_gives_no_buy_price(venue, yes, no):
    venue["KXNBAMVP"] = [_event("KXNBAMVP-27", "MVP", [_market("KXNBAMVP-27-A", "A", yes, no)])]
    rows = kalshi.search_markets({"params": {"series_ticker": "KXNBAMVP"}})["data"]["markets"]
    assert rows and all("yes_ask" not in row and "no_ask" not in row for row in rows)


@pytest.mark.parametrize(
    "yes_ask, no_ask",
    [(45, 30), (60, 39.9), (0, 100), (100, 1), (-5, 105), (True, 99), ("51", "51"), (None, 51), (float("nan"), 51)],
)
def test_a_row_keeps_a_buy_price_only_when_it_is_one(monkeypatch, yes_ask, no_ask):
    """A buy price handed in by the search is kept only in range and when the two make a dollar or more."""
    row = {"event_ticker": "KXNBAMVP-27", "ticker": "KXNBAMVP-27-A", "status": "active", "yes_bid": 40, "no_bid": 50}
    reply = {"status": True, "data": {"markets": [dict(row, yes_ask=yes_ask, no_ask=no_ask)]}}
    monkeypatch.setattr(kalshi, "search_markets", lambda request: reply)
    (event,) = markets_connector._search_kalshi("", "nba", series_ticker="KXNBAMVP")
    (market,) = event["markets"]
    assert "yes_ask" not in market and "no_ask" not in market
    reply["data"]["markets"][0].update(yes_ask=50, no_ask=60)
    (event,) = markets_connector._search_kalshi("", "nba", series_ticker="KXNBAMVP")
    assert (event["markets"][0]["yes_ask"], event["markets"][0]["no_ask"]) == (50, 60)


def test_a_buy_price_is_read_from_the_exact_bid(venue):
    """A NO bid of 6.3 was rounded to 6 first, so the YES buy price read 94 instead of 93.7."""
    venue["KXNBAMVP"] = [_event("KXNBAMVP-27", "MVP", [_market("KXNBAMVP-27-A", "A", "0.9370", "0.0630")])]
    (row,) = kalshi.search_markets({"params": {"series_ticker": "KXNBAMVP"}})["data"]["markets"]
    assert (row["yes_ask"], row["no_ask"]) == (93.7, 6.3)


def test_a_game_line_gives_its_bid_and_its_buy_price(venue):
    """The line read 51, the buy price, where every other row gave its bid."""
    venue["KXNBATOTAL"] = [
        _event(
            "KXNBATOTAL-26DEC23DENLAL",
            "Denver vs Los Angeles L: Total Points",
            [_market("KXNBATOTAL-26DEC23DENLAL-228", "Full Game: Over 228.5 points scored", "0.4900", "0.4900")],
        )
    ]
    (event,) = markets.get_game_lines(sport="nba", line="total", date="2026-12-23")["data"]["kalshi"]
    (line,) = event["markets"]
    assert (line["yes_price"], line["no_price"], line["yes_ask"], line["no_ask"]) == (49, 49, 51, 51)
