"""A college contract prices the game of the schools it names, and only that game.

No network: ESPN's and Kalshi's `_http_fetch` serve small payloads in each API's shape.
"""

import json

import pytest

from sports_skills import _espn_base, markets
from sports_skills.kalshi import _connector as kalshi

DAY = "26DEC22"


def _team(side, school, mascot, code):
    return {
        "homeAway": side,
        "team": {"id": code, "location": school, "displayName": f"{school} {mascot}", "abbreviation": code},
    }


def _game(event_id, away, home, start="2026-12-23T01:00Z"):
    return {
        "id": str(event_id),
        "date": start,
        "status": {"type": {"name": "STATUS_SCHEDULED"}},
        "competitions": [{"date": start, "competitors": [_team("away", *away), _team("home", *home)]}],
    }


def _listing(away, home, series="KXNCAAMBGAME"):
    """A Kalshi winner event: (school as Kalshi titles it, Kalshi code) per side."""
    ticker = f"{series}-{DAY}{away[1]}{home[1]}"
    return {
        "event_ticker": ticker,
        "title": f"{away[0]} vs {home[0]}",
        "markets": [
            {"ticker": f"{ticker}-{code}", "title": f"{label} wins", "yes_bid_dollars": price, "status": "active"}
            for (label, code), price in ((away, "0.40"), (home, "0.58"))
        ],
    }


@pytest.fixture
def board(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")

    def run(games, listings, sport="cbb"):
        monkeypatch.setattr(_espn_base, "_cache", {})
        monkeypatch.setattr(kalshi, "_cache", {})
        monkeypatch.setattr(_espn_base, "_http_fetch", lambda *a, **k: (json.dumps({"events": games}).encode(), None))
        monkeypatch.setattr(kalshi, "_http_fetch", lambda url: (json.dumps({"events": listings}).encode(), None))
        result = markets.get_todays_markets(sport=sport, date="2026-12-22", view="board")
        rows = sorted((row["event_id"], row["away_ticker"]) for row in result["data"]["moneyline_board"])
        return rows, result["data"].get("warnings") or []

    return run


FAU = ("Florida Atlantic", "Owls", "FAU")
FLORIDA = ("Florida", "Gators", "FLA")
MIAMI_OH = ("Miami (OH)", "RedHawks", "M-OH")
MIAMI = ("Miami", "Hurricanes", "MIA")
FLORIDA_MIAMI = _listing(("Florida", "FLA"), ("Miami", "MIA"))


@pytest.mark.parametrize("sport, series", [("cbb", "KXNCAAMBGAME"), ("cfb", "KXNCAAFGAME")])
def test_florida_is_not_florida_atlantic_nor_miami_miami_oh(board, sport, series):
    listing = _listing(("Florida", "FLA"), ("Miami", "MIA"), series)
    assert board([_game(1, FAU, MIAMI_OH)], [listing], sport)[0] == []
    # The game Kalshi does list still gets its price.
    assert board([_game(2, FLORIDA, MIAMI)], [listing], sport)[0] == [("2", f"{series}-{DAY}FLAMIA-FLA")]


def test_on_one_slate_the_contract_goes_only_to_the_schools_it_names(board):
    rows, _ = board([_game(1, FAU, MIAMI_OH), _game(2, FLORIDA, MIAMI)], [FLORIDA_MIAMI])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]


def test_miami_alone_is_not_miami_oh(board):
    toledo = ("Toledo", "Rockets", "TOL")
    rows, _ = board([_game(1, toledo, MIAMI_OH)], [_listing(("Toledo", "TOL"), ("Miami", "MIA"))])
    assert rows == []


def test_a_school_whose_name_starts_another_on_the_same_slate(board):
    kansas_city = ("Kansas City", "Roos", "UMKC")
    corpus_christi = ("Texas A&M-Corpus Christi", "Islanders", "AMCC")
    kansas = ("Kansas", "Jayhawks", "KU")
    texas_am = ("Texas A&M", "Aggies", "TA&M")
    listing = _listing(("Kansas", "KAN"), ("Texas A&M", "TXAM"))
    games = [_game(1, kansas_city, corpus_christi), _game(2, kansas, texas_am)]
    rows, _ = board(games, [listing])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22KANTXAM-KAN")]
    # Kansas State and Texas A&M stay schools of their own, as before.
    kansas_state = ("Kansas State", "Wildcats", "KSU")
    texas = ("Texas", "Longhorns", "TEX")
    assert board([_game(1, kansas_state, texas)], [_listing(("Kansas", "KAN"), ("Texas", "TX"))])[0] == []
    assert board([_game(1, kansas_state, texas_am)], [_listing(("Kansas St.", "KSU"), ("Texas", "TX"))])[0] == []


def test_a_contract_two_games_claim_by_name_goes_to_neither(board):
    # Two schedule rows name the same two schools, each under codes Kalshi does not use.
    games = [
        _game(1, ("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM")),
        _game(2, ("Florida", "Gators", "FLOR"), ("Miami", "Hurricanes", "MIAM")),
    ]
    rows, warnings = board(games, [FLORIDA_MIAMI])
    assert rows == []
    assert any("KXNCAAMBGAME-26DEC22FLAMIA" in w and "more than one game" in w for w in warnings)


def test_a_contract_two_games_claim_stays_with_the_exact_match(board):
    games = [_game(1, ("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM")), _game(2, FLORIDA, MIAMI)]
    rows, warnings = board(games, [FLORIDA_MIAMI])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]
    assert any("more than one game" in w for w in warnings)
