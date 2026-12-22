"""markets.get_game_lines: over/unders and spreads for a night, or the ladder of one game."""

import pytest

from sports_skills import markets
from sports_skills.kalshi import _connector as kalshi


def _event(series, day, pair, title, rungs):
    """One Kalshi line event; ``rungs`` is ``[(title, yes, no), ...]``."""
    ticker = f"{series}-{day}{pair}"
    return {
        "event_ticker": ticker,
        "title": title,
        "markets": [
            {
                "ticker": f"{ticker}-{i}",
                "title": rung,
                "status": "active",
                "yes_bid_dollars": f"{yes / 100:.4f}",
                "no_bid_dollars": f"{no / 100:.4f}",
            }
            for i, (rung, yes, no) in enumerate(rungs)
        ],
    }


OVERS = [(f"Full Game: Over {n}.5 points scored", yes, 98 - yes) for n, yes in ((200, 96), (220, 71), (228, 49), (240, 22), (260, 3))]
MARGINS = [
    ("Los Angeles L wins by over 9.5 points", 18, 80),
    ("Los Angeles L wins by over 2.5 points", 47, 51),
    ("Denver wins by over 1.5 points", 41, 57),
]


@pytest.fixture
def venue(monkeypatch):
    """Fake Kalshi; ``venue[series]`` is its open events, or an error message."""
    series = {}

    def fetch(query, max_events, ttl=60):
        events = series.get(query["series_ticker"], [])
        return ([], {"error": True, "message": events}) if isinstance(events, str) else (events, None)

    monkeypatch.setattr(kalshi, "_fetch_events_paged", fetch)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    series["KXNBATOTAL"] = [
        _event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Total Points", OVERS),
        _event("KXNBATOTAL", "26DEC25", "MIABOS", "Miami vs Boston: Total Points", OVERS),
    ]
    series["KXNBASPREAD"] = [_event("KXNBASPREAD", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Spread", MARGINS)]
    return series


def _titles(result):
    return [[m["title"] for m in event["markets"]] for event in result["data"]["kalshi"]]


def test_a_night_gives_each_games_total_and_spread_nearest_even(venue):
    result = markets.get_game_lines(sport="nba", date="2026-12-23")
    assert _titles(result) == [["Full Game: Over 228.5 points scored"], ["Los Angeles L wins by over 2.5 points"]]
    assert [event["line"] for event in result["data"]["kalshi"]] == ["total", "spread"]
    assert result["data"]["kalshi"][0]["markets"][0]["yes_price"] == 51
    assert result["data"]["dates_listed"] == ["2026-12-23", "2026-12-25"]


def test_a_slate_says_that_no_game_is_missing(venue):
    """"16 of 407 lines" read as a part of the slate, and a right "biggest spread" was refused."""
    result = markets.get_game_lines(sport="nba", date="2026-12-23")
    assert result["message"].startswith("The main line of every game listed")
    assert result["message"].endswith("so no game is missing.")


def test_a_price_is_what_a_buyer_pays(venue):
    """The best bid was given as the price, so every pick read one cent less than it costs."""
    line = markets.get_game_lines(sport="nba", date="2026-12-23")["data"]["kalshi"][0]["markets"][0]
    # Bids of 49 for yes and 49 for no: either side costs what the other side's best bid leaves of a dollar.
    assert (line["yes_price"], line["no_price"]) == (51, 51)


def test_the_main_line_is_the_one_nearest_even_in_the_middle_of_its_market(venue):
    """A thin line's buy price can sit nearer 50 than the real main line's."""
    rungs = [("Full Game: Over 220.5 points scored", 20, 49), ("Full Game: Over 228.5 points scored", 52, 46)]
    venue["KXNBATOTAL"] = [_event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Total Points", rungs)]
    assert _titles(markets.get_game_lines(sport="nba", date="2026-12-23", line="total")) == [["Full Game: Over 228.5 points scored"]]


def test_one_game_gives_every_line_that_is_still_in_doubt(venue):
    result = markets.get_game_lines(sport="nba", query="Lakers", line="total")
    assert _titles(result) == [[f"Full Game: Over {n}.5 points scored" for n in (220, 228, 240)]]
    assert result["data"]["lines_listed"] == 5
    assert "below 10 or above 90 cents" in result["message"]


def test_no_line_yet_says_which_dates_have_one(venue):
    result = markets.get_game_lines(sport="nba", query="Lakers", date="2026-12-25")
    assert result["status"] is True and result["data"]["kalshi"] == []
    assert result["data"]["dates_listed"] == ["2026-12-23"]
    # "Is the over worth it?" went on to four more lookups and the web, 38 seconds, for a line that was not out.
    assert "not open yet" in result["message"] and "no other lookup has it" in result["message"]


def test_league_names_are_understood(venue):
    venue["KXEPLTOTAL"] = [
        _event("KXEPLTOTAL", "26DEC26", "AVLLEE", "Aston Villa vs Leeds United: Total Goals", [("Over 2.5 goals scored", 50, 49)])
    ]
    assert _titles(markets.get_game_lines(sport="premier-league", line="total")) == [["Over 2.5 goals scored"]]


def test_a_line_that_could_not_be_read_is_named_and_a_full_outage_is_an_error(venue):
    venue["KXNBASPREAD"] = "HTTP 429"
    assert markets.get_game_lines(sport="nba")["data"]["warnings"] == ["spread lines could not be read: HTTP 429"]
    assert markets.get_game_lines(sport="nba", line="spread")["status"] is False


@pytest.mark.parametrize("bad, choice", [({"sport": "tennis"}, "nba"), ({"sport": "nba", "line": "moneyline"}, "total, spread")])
def test_an_unknown_sport_or_line_lists_the_choices(venue, bad, choice):
    result = markets.get_game_lines(**bad)
    assert result["status"] is False and choice in result["message"]


def test_the_first_lines_send_spreads_and_totals_here():
    # An agent reads only the first line when it picks a command. "Favored by how much?" went to a
    # search of every venue, and "good over bets" to a scan that has no totals.
    first = markets.get_game_lines.__doc__.splitlines()[0]
    assert "favored by how much" in first and "over bets" in first
    assert "not totals or spreads" in markets.scan_ev.__doc__.splitlines()[0]
