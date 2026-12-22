"""markets.get_season_odds: who is favored for a title, a conference or a season award."""

import pytest

from sports_skills import markets
from sports_skills.cli import _REGISTRY
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets._connector import SEASON_ODDS_SERIES


def _event(ticker, title, prices):
    """One open season market; ``prices`` is ``[(name, yes, no), ...]`` in cents."""
    return {
        "event_ticker": ticker,
        "title": title,
        "markets": [
            {
                "ticker": f"{ticker}-{i}",
                "title": f"Will {name} win?",
                "status": "active",
                "yes_bid_dollars": f"{yes / 100:.4f}",
                "no_bid_dollars": f"{no / 100:.4f}",
            }
            for i, (name, yes, no) in enumerate(prices)
        ],
    }


@pytest.fixture
def venue(monkeypatch):
    """Fake Kalshi; ``venue[series]`` is its open events, or an error message."""
    series, asked = {}, []

    def fetch(query, max_events, ttl=60):
        asked.append(query["series_ticker"])
        events = series.get(query["series_ticker"], [])
        return ([], {"error": True, "message": events}) if isinstance(events, str) else (events, None)

    monkeypatch.setattr(kalshi, "_fetch_events_paged", fetch)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    series["asked"] = asked
    return series


MVP = [("Longshot", 0, 99), ("Luka", 25, 74), ("Victor", 68, 31), ("Giannis", 3, 96)]


def test_an_award_is_read_from_its_own_market_with_the_favorite_first(venue):
    venue["KXNBAMVP"] = [_event("KXNBAMVP-27", "Pro Basketball MVP Winner", MVP)]
    result = markets.get_season_odds(sport="nba", market="MVP")
    assert result["status"] is True
    assert venue["asked"] == ["KXNBAMVP"]
    (event,) = result["data"]["kalshi"]
    assert event["title"] == "Pro Basketball MVP Winner"
    assert [(m["title"], m["yes_price"]) for m in event["markets"]] == [
        ("Will Victor win?", 69),
        ("Will Luka win?", 26),
        ("Will Giannis win?", 4),
        ("Will Longshot win?", 1),  # nobody bids YES, but YES is for sale at 1
    ]


def test_only_the_leading_names_are_shown_and_the_answer_says_how_many_there_are(venue):
    venue["KXSB"] = [_event("KXSB-27", "Pro Football Champion", [(f"Team {i}", i, 99 - i) for i in range(1, 21)])]
    result = markets.get_season_odds(sport="nfl")
    assert [m["yes_price"] for m in result["data"]["kalshi"][0]["markets"]] == [21, 20, 19, 18, 17, 16, 15, 14, 13, 12]
    assert result["data"]["names_listed"] == 20
    assert "10 of 20" in result["message"]


@pytest.mark.parametrize(
    "sport, market, series",
    [
        ("nba", None, "KXNBA"),
        ("nba", "title", "KXNBA"),
        ("nfl", "Super Bowl", "KXSB"),
        ("nhl", "stanley-cup", "KXNHL"),
        ("nba", "West", "KXNBAWEST"),
        ("nfl", "AFC", "KXNFLAFCCHAMP"),
        ("nfl", "offensive rookie", "KXNFLOROTY"),
        ("cfb", "Heisman", "KXHEISMAN"),
        ("premier-league", "champion", "KXPREMIERLEAGUE"),
        ("f1", "constructors", "KXF1CONSTRUCTORS"),
    ],
)
def test_the_market_is_named_the_way_people_say_it(venue, sport, market, series):
    markets.get_season_odds(sport=sport, market=market)
    assert venue["asked"] == [series]


def test_rows_with_the_same_title_say_who_each_one_is_for(venue):
    # Every row of the NHL MVP market is "Who will win Hart Memorial Trophy?".
    event = _event("KXNHLHART-27", "NHL Hart Memorial Trophy", [("a", 93, 6), ("b", 2, 97)])
    for row, name in zip(event["markets"], ("Connor McDavid", "Kirill Kaprizov")):
        row.update(title="Who will win Hart Memorial Trophy?", yes_sub_title=name)
    venue["KXNHLHART"] = [event]
    rows = markets.get_season_odds(sport="nhl", market="mvp")["data"]["kalshi"][0]["markets"]
    assert [row["title"] for row in rows] == [
        "Who will win Hart Memorial Trophy: Connor McDavid",
        "Who will win Hart Memorial Trophy: Kirill Kaprizov",
    ]


def test_a_title_that_already_tells_rows_apart_is_left_alone(venue):
    event = _event("KXNBAMVP-27", "Pro Basketball MVP Winner", MVP)
    for row in event["markets"]:
        row["yes_sub_title"] = "someone"
    venue["KXNBAMVP"] = [event]
    rows = markets.get_season_odds(sport="nba", market="mvp")["data"]["kalshi"][0]["markets"]
    assert rows[0]["title"] == "Will Victor win?"


def test_an_unknown_market_lists_the_ones_there_are(venue):
    result = markets.get_season_odds(sport="nba", market="best dunk")
    assert result["status"] is False
    assert "mvp" in result["message"] and "west" in result["message"]
    assert markets.get_season_odds(sport="curling")["status"] is False
    assert venue["asked"] == []


def test_a_market_that_is_not_open_says_so(venue):
    result = markets.get_season_odds(sport="mlb", market="champion")
    assert result["status"] is True
    assert result["data"]["kalshi"] == []
    assert "not open" in result["message"]


def test_a_failed_read_is_an_error(venue):
    venue["KXNBAMVP"] = "HTTP 429"
    result = markets.get_season_odds(sport="nba", market="mvp")
    assert result["status"] is False
    assert "HTTP 429" in result["message"]


def test_the_command_line_has_it():
    assert _REGISTRY["markets"]["get_season_odds"] == {"required": ["sport"], "optional": ["market"]}


def test_every_sport_has_a_champion():
    assert all("champion" in series for series in SEASON_ODDS_SERIES.values())


def test_the_first_line_names_awards_and_titles():
    # An agent reads only the first line when it picks a command.
    first = markets.get_season_odds.__doc__.splitlines()[0]
    assert "MVP" in first and "champion" in first


def test_a_price_below_a_cent_mark_is_still_what_a_buyer_pays(venue):
    """The Hart Trophy on 2026-12-22: a bid in tenths of a cent was shown as the price, 1.8 for a name that cost 4.2."""
    venue["KXNHLHART"] = [
        _event("KXNHLHART-27", "Hart", [("Connor", 93, 6.4), ("Linus", 1, 98.1), ("Kirill", 1.8, 95.8), ("Quinn", 0.5, 98.1)])
    ]
    (event,) = markets.get_season_odds(sport="nhl", market="mvp")["data"]["kalshi"]
    assert [(m["title"].split()[1], m["yes_price"], m["no_price"]) for m in event["markets"]] == [
        ("Connor", 93.6, 7),
        ("Kirill", 4.2, 98.2),
        ("Linus", 1.9, 99),
        ("Quinn", 1.9, 99.5),
    ]


def test_the_favorite_is_the_name_the_market_rates_highest_not_the_dearest_to_buy(venue):
    """A thin book asks more: Colorado, bid 20 and sold at 21, came second to Edmonton, bid 12 and sold at 22."""
    venue["KXNHL"] = [_event("KXNHL-27", "Stanley Cup", [("Edmonton", 12, 78), ("Colorado", 20, 79)])]
    result = markets.get_season_odds(sport="nhl")
    (event,) = result["data"]["kalshi"]
    assert [(m["title"], m["yes_price"]) for m in event["markets"]] == [("Will Colorado win?", 21), ("Will Edmonton win?", 22)]
    assert "what a buyer pays" in result["message"]


def test_a_name_nobody_sells_yes_on_is_not_listed_by_its_bid(venue):
    """Bid 99 for YES and nobody bidding NO: YES has no seller, so 99 is not a price anyone can pay."""
    venue["KXSB"] = [_event("KXSB-27", "Champion", [("Leader", 99, 0), ("Other", 3, 96)])]
    result = markets.get_season_odds(sport="nfl")
    (event,) = result["data"]["kalshi"]
    assert [(m["yes_price"], m["no_price"]) for m in event["markets"]] == [(4, 97)]
    assert result["data"]["names_listed"] == 1
