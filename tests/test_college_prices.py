"""College games whose teams Kalshi and ESPN abbreviate differently still get their price."""

import pytest

from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as markets


def _listing(day, away, home, away_name, home_name):
    ticker = f"KXNCAAMBGAME-{day}{away}{home}"
    return {
        "event_ticker": ticker,
        "title": f"{away_name} vs {home_name}",
        "status": "open",
        "markets": [
            {"ticker": f"{ticker}-{home}", "title": f"{home_name} wins", "status": "active", "yes_bid": 58, "no_bid": 41},
            {"ticker": f"{ticker}-{away}", "title": f"{away_name} wins", "status": "active", "yes_bid": 40, "no_bid": 59},
        ],
    }


# ESPN's school for each team (its ``location``): the whole name a Kalshi title must give.
_SCHOOL = {
    "Oklahoma Sooners": "Oklahoma",
    "Oklahoma State Cowboys": "Oklahoma State",
    "SMU Mustangs": "SMU",
    "Indiana State Sycamores": "Indiana State",
    "Kansas Jayhawks": "Kansas",
    "St. Thomas Tommies": "St. Thomas",
    "Hawai'i Rainbow Warriors": "Hawai'i",
    "Wright State Raiders": "Wright State",
    "Miami (OH) RedHawks": "Miami (OH)",
    "Long Island University Sharks": "Long Island University",
    "San Diego State Aztecs": "San Diego State",
}


def _game(away, away_code, home, home_code, start="2026-12-23T01:00Z"):
    return {
        "sport": "cbb",
        "event_id": f"{away_code}{home_code}",
        "name": f"{away} at {home}",
        "start_time": start,
        "status": "not_started",
        "home": {"name": home, "abbreviation": home_code, "id": "1", "location": _SCHOOL[home]},
        "away": {"name": away, "abbreviation": away_code, "id": "2", "location": _SCHOOL[away]},
        "espn_odds": {},
    }


@pytest.fixture
def board(monkeypatch):
    def run(games, listings, page=200):
        asked = []

        def request(endpoint, params=None, ttl=0):
            # Kalshi's events list, ``page`` events at a time, with a cursor while more remain.
            asked.append((endpoint, dict(params or {})))
            if (params or {}).get("status") != "open":
                return {"events": [], "cursor": ""}
            start = int((params or {}).get("cursor") or 0)
            more = start + page < len(listings)
            return {"events": listings[start : start + page], "cursor": str(start + page) if more else ""}

        monkeypatch.setenv(markets.ODDS_CACHE_ENV, "0")
        monkeypatch.setattr(kalshi, "_request", request)
        monkeypatch.setattr(markets, "_search_kalshi", lambda *a, **k: pytest.fail("a college listing is not searched by text"))
        monkeypatch.setattr(markets, "_fetch_all_schedules", lambda *a, **k: (games, []))
        data = markets.get_todays_markets({"params": {"sport": "cbb", "date": "2026-12-22", "view": "board"}})["data"]
        return {row["name"]: (row["away_ticker"][-4:], row["away_probability"]) for row in data["moneyline_board"]}, asked

    return run


@pytest.mark.parametrize(
    "game, listing",
    [
        (("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU"), ("OKLA", "SMU", "Oklahoma", "SMU")),
        (("Indiana State Sycamores", "INST", "Kansas Jayhawks", "KU"), ("INDS", "KAN", "Indiana St.", "Kansas")),
        (("St. Thomas Tommies", "STMN", "Hawai'i Rainbow Warriors", "HAW"), ("STTH", "HAWI", "St. Thomas", "Hawaii")),
        (("Wright State Raiders", "WRST", "Miami (OH) RedHawks", "M-OH"), ("WRGT", "MOH", "Wright St.", "Miami (OH)")),
        (("Long Island University Sharks", "LIU", "San Diego State Aztecs", "SDSU"), ("LIU", "SDST", "LIU", "San Diego St.")),
    ],
)
def test_a_game_is_found_by_its_schools_when_the_codes_differ(board, game, listing):
    rows, _ = board([_game(*game)], [_listing("26DEC22", *listing)])
    assert rows == {f"{game[0]} at {game[2]}": (f"-{listing[0]}"[-4:], 0.41)}


def test_another_day_or_another_opponent_is_not_this_game(board):
    game = _game("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU")
    assert board([game], [_listing("26DEC23", "OKLA", "SMU", "Oklahoma", "SMU")])[0] == {}
    assert board([game], [_listing("26DEC22", "OKLA", "TCU", "Oklahoma", "TCU")])[0] == {}
    assert board([game], [_listing("26DEC22", "OKLA", "SMU", "Oklahoma St.", "SMU")])[0] == {}
    cowboys = _game("Oklahoma State Cowboys", "OKST", "SMU Mustangs", "SMU")
    assert board([cowboys], [_listing("26DEC22", "OKLA", "SMU", "Oklahoma", "SMU")])[0] == {}
    # The same two schools the other way round, meeting once on a day read whole, is this meeting.
    reversed_ = [_listing("26DEC22", "SMU", "OKLA", "SMU", "Oklahoma")]
    # Each side is read from its own contract: here Oklahoma's carries the 58/41 quote.
    assert board([game], reversed_)[0] == {"Oklahoma Sooners at SMU Mustangs": ("OKLA", 0.59)}
    # It is not known to be the meeting ESPN lists when they meet twice.
    again = dict(_game("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU", start="2026-12-22T18:00Z"), event_id="OUSMU2")
    assert board([game, again], [_listing("26DEC22", "SMU", "OKLA", "SMU", "Oklahoma")])[0] == {}


def test_a_busy_saturday_reads_every_listing(board):
    # 150 games are 300 markets; a read that stopped at the first page missed the game.
    game = _game("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU")
    others = [_listing("26DEC22", f"A{n:03d}", f"H{n:03d}", f"Away {n}", f"Home {n}") for n in range(150)]
    rows, asked = board([game], others + [_listing("26DEC22", "OKLA", "SMU", "Oklahoma", "SMU")], page=100)
    assert rows == {"Oklahoma Sooners at SMU Mustangs": ("OKLA", 0.41)}
    pages = [params for endpoint, params in asked if endpoint == "/events" and params["status"] == "open"]
    assert [params.get("cursor", "") for params in pages] == ["", "100"]
    assert {params["series_ticker"] for params in pages} == {"KXNCAAMBGAME"}


def _old_game(away, away_code, home, home_code, start="2026-12-23T01:00Z"):
    """A schedule row as main built it before ESPN's school name was carried: no location, no mascot."""
    return {
        "sport": "cbb",
        "event_id": f"{away_code}{home_code}",
        "name": f"{away} at {home}",
        "start_time": start,
        "status": "not_started",
        "home": {"name": home, "abbreviation": home_code, "id": "1"},
        "away": {"name": away, "abbreviation": away_code, "id": "2"},
        "espn_odds": {},
    }


@pytest.mark.parametrize(
    "game, listing",
    [
        (("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU"), ("OKLA", "SMU", "Oklahoma", "SMU")),
        (("Indiana State Sycamores", "INST", "Kansas Jayhawks", "KU"), ("INDS", "KAN", "Indiana St.", "Kansas")),
        (("St. Thomas Tommies", "STMN", "Hawai'i Rainbow Warriors", "HAW"), ("STTH", "HAWI", "St. Thomas", "Hawaii")),
        (("Wright State Raiders", "WRST", "Miami (OH) RedHawks", "M-OH"), ("WRGT", "MOH", "Wright St.", "Miami (OH)")),
        (("Long Island University Sharks", "LIU", "San Diego State Aztecs", "SDSU"), ("LIU", "SDST", "LIU", "San Diego St.")),
    ],
)
def test_a_row_with_only_display_names_and_codes_does_not_guess_the_school(monkeypatch, game, listing):
    """The old payload shape: ESPN does not say where the school ends, so a school label is not read as it."""
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "0")
    monkeypatch.setattr(kalshi, "_request", lambda endpoint, params=None, ttl=0: {"events": [_listing("26DEC22", *listing)] if params["status"] == "open" else []})
    monkeypatch.setattr(markets, "_fetch_all_schedules", lambda *a, **k: ([_old_game(*game)], []))
    data = markets.get_todays_markets({"params": {"sport": "cbb", "date": "2026-12-22", "view": "board"}})["data"]
    assert data["moneyline_board"] == []
    ticker = _listing("26DEC22", *listing)["event_ticker"]
    assert len([w for w in data.get("warnings") or [] if ticker in w]) <= 1
