"""markets.get_player_props: a night's player lines in one call, or every line for one player."""

import io
import urllib.error

import pytest

from sports_skills import markets
from sports_skills.kalshi import _connector as kalshi


def _event(series, day, pair, teams, stat, lines, status="active"):
    """One Kalshi prop event; ``lines`` is ``[(player, "25+ points", yes, no), ...]``."""
    ticker = f"{series}-{day}{pair}"
    return {
        "event_ticker": ticker,
        "title": f"{teams}: {stat}",
        "markets": [
            {
                "ticker": f"{ticker}-{player.replace(' ', '').upper()}-{line.split('+')[0]}",
                "title": f"{player}: {line}",
                "status": status,
                "yes_bid_dollars": f"{yes / 100:.4f}",
                "no_bid_dollars": f"{no / 100:.4f}",
            }
            for player, line, yes, no in lines
        ],
    }


OKC = ("26DEC22", "DETOKC", "Detroit vs Oklahoma City")
POINTS = [
    ("Shai Gilgeous-Alexander", "25+ points", 78, 19),
    ("Shai Gilgeous-Alexander", "30+ points", 61, 38),
    ("Shai Gilgeous-Alexander", "40+ points", 17, 81),
    ("Chet Holmgren", "20+ points", 44, 54),
    ("Chet Holmgren", "15+ points", 71, 27),
    ("Jalen Duren", "15+ points", 52, 46),
    ("Kevin Huerter", "5+ points", 80, 11),
    ("Bench Player", "5+ points", 0, 0),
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
    return series


def _titles(result):
    return [m["title"] for event in result["data"]["kalshi"] for m in event["markets"]]


def test_a_night_lists_the_line_nearest_even_for_each_games_top_players(venue):
    venue["KXNBAPTS"] = [_event("KXNBAPTS", *OKC, "Points", POINTS)]
    venue["KXNBAREB"] = [_event("KXNBAREB", *OKC, "Rebounds", [("Chet Holmgren", "8+ rebounds", 55, 43)])]
    result = markets.get_player_props(sport="nba")
    assert _titles(result) == [
        "Shai Gilgeous-Alexander: 30+ points",
        "Chet Holmgren: 20+ points",
        "Jalen Duren: 15+ points",
        "Chet Holmgren: 8+ rebounds",
    ]
    event = result["data"]["kalshi"][0]
    assert (event["source"], event["price_unit"], event["stat"], event["game_date"]) == (
        "kalshi",
        "cents",
        "points",
        "2026-12-22",
    )
    assert (event["markets"][0]["yes_price"], event["markets"][0]["no_price"]) == (62, 39)
    assert result["data"]["lines_listed"] == 8


def test_one_player_gets_every_line(venue):
    venue["KXNBAPTS"] = [_event("KXNBAPTS", *OKC, "Points", POINTS)]
    result = markets.get_player_props(sport="nba", query="Shai Gilgeous-Alexander")
    assert _titles(result) == [f"Shai Gilgeous-Alexander: {n}+ points" for n in (25, 30, 40)]


def test_an_accent_left_out_still_finds_the_player(venue):
    lines = [("Luka Dončić", "30+ points", 55, 43), ("Austin Reaves", "20+ points", 50, 48)]
    venue["KXNBAPTS"] = [_event("KXNBAPTS", "26DEC23", "DENLAL", "Denver vs Los Angeles L", "Points", lines)]
    for name in ("Luka Doncic", "Luka Dončić"):
        assert _titles(markets.get_player_props(sport="nba", query=name)) == ["Luka Dončić: 30+ points"]


def test_a_night_with_one_player_listed_shows_that_players_main_line(venue):
    venue["KXNBAPTS"] = [_event("KXNBAPTS", *OKC, "Points", POINTS[:3])]
    assert _titles(markets.get_player_props(sport="nba")) == ["Shai Gilgeous-Alexander: 30+ points"]


def test_a_rate_limited_list_is_asked_again_twice(monkeypatch):
    waits, answers = [], [429, 429, 200]

    def urlopen(req, timeout, context):
        code = answers.pop(0)
        if code == 200:
            return io.BytesIO(b"{}")
        raise urllib.error.HTTPError(req.full_url, code, "Too Many Requests", {}, io.BytesIO(b""))

    monkeypatch.setattr(kalshi.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(kalshi.time, "sleep", waits.append)
    assert kalshi._live_http_fetch("https://example.test/events") == (b"{}", None)
    assert waits == [1, 2]


def test_a_busy_night_shows_fewer_players_a_game_not_fewer_games(venue):
    venue["KXNBAPTS"] = [
        _event("KXNBAPTS", "26DEC22", f"AA{i:02d}", f"Team {i} vs Rival", "Points", POINTS) for i in range(40)
    ]
    result = markets.get_player_props(sport="nba", stat="points")
    assert _titles(result) == ["Shai Gilgeous-Alexander: 30+ points"] * 40


def test_date_and_stat_narrow_the_list(venue):
    lines = [("Josh Allen", "2+ passing touchdowns", 48, 50)]
    venue["KXNFLPASSTDS"] = [
        _event("KXNFLPASSTDS", d, "BUFDEN", "Buffalo vs Denver", "Passing TDs", lines) for d in ("26DEC25", "26DEC27")
    ]
    venue["KXNFLTD"] = [
        _event("KXNFLTD", "26DEC25", "BUFDEN", "Buffalo vs Denver", "TDs", [("James Cook", "1+ touchdowns", 60, 38)])
    ]
    result = markets.get_player_props(sport="nfl", stat="passing_touchdowns", date="2026-12-27")
    assert [e["game_date"] for e in result["data"]["kalshi"]] == ["2026-12-27"]
    assert _titles(result) == ["Josh Allen: 2+ passing touchdowns"]


def test_nothing_listed_says_which_dates_have_lines(venue):
    venue["KXNFLTD"] = [
        _event(
            "KXNFLTD",
            "26DEC24",
            "HOUPHI",
            "Houston vs Philadelphia",
            "TDs",
            [("Saquon Barkley", "1+ touchdowns", 60, 38)],
        )
    ]
    result = markets.get_player_props(sport="nfl", date="2026-12-27")
    assert result["status"] is True and result["data"]["kalshi"] == []
    assert result["data"]["dates_listed"] == ["2026-12-24"]


def test_a_stat_that_could_not_be_read_is_named_and_a_full_outage_is_an_error(venue):
    venue["KXNBAPTS"] = [_event("KXNBAPTS", *OKC, "Points", POINTS)]
    venue["KXNBAAST"] = "HTTP 429"
    result = markets.get_player_props(sport="nba")
    assert result["data"]["warnings"] == ["assists lines could not be read: HTTP 429"]
    assert markets.get_player_props(sport="nba", stat="assists")["status"] is False


@pytest.mark.parametrize(
    "bad", [{"sport": "nhl"}, {"sport": "nba", "stat": "touchdowns"}, {"sport": "nba", "date": "tonight"}]
)
def test_an_unknown_sport_stat_or_date_is_an_error_that_lists_the_choices(venue, bad):
    result = markets.get_player_props(**bad)
    assert result["status"] is False
    assert {"nhl": "nba, nfl", "nba": "points" if "stat" in bad else "YYYY-MM-DD"}[bad["sport"]] in result["message"]
