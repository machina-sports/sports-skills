"""College games whose teams Kalshi and ESPN abbreviate differently still get their price."""

import pytest

from sports_skills.markets import _connector as markets


def _listing(day, away, home, away_name, home_name):
    ticker = f"KXNCAAMBGAME-{day}{away}{home}"
    return {
        "event_ticker": ticker,
        "title": f"{away_name} vs {home_name}",
        "status": "open",
        "markets": [
            {"ticker": f"{ticker}-{home}", "title": f"{home_name} wins", "status": "active", "yes_price": 58, "no_price": 41},
            {"ticker": f"{ticker}-{away}", "title": f"{away_name} wins", "status": "active", "yes_price": 40, "no_price": 59},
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
    def run(games, listings):
        asked = []

        def search(entity, sport, report=None, series_ticker=None, limit=200):
            asked.append((entity, series_ticker, limit))
            return listings if series_ticker else []

        monkeypatch.setenv(markets.ODDS_CACHE_ENV, "0")
        monkeypatch.setattr(markets, "_search_kalshi", search)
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
    assert rows == {f"{game[0]} at {game[2]}": (f"-{listing[0]}"[-4:], 0.4)}


def test_another_day_or_another_opponent_is_not_this_game(board):
    game = _game("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU")
    assert board([game], [_listing("26DEC23", "OKLA", "SMU", "Oklahoma", "SMU")])[0] == {}
    assert board([game], [_listing("26DEC22", "OKLA", "TCU", "Oklahoma", "TCU")])[0] == {}
    assert board([game], [_listing("26DEC22", "OKLA", "SMU", "Oklahoma St.", "SMU")])[0] == {}
    cowboys = _game("Oklahoma State Cowboys", "OKST", "SMU Mustangs", "SMU")
    assert board([cowboys], [_listing("26DEC22", "OKLA", "SMU", "Oklahoma", "SMU")])[0] == {}
    # The same two schools the other way round is not the meeting ESPN lists.
    assert board([game], [_listing("26DEC22", "SMU", "OKLA", "SMU", "Oklahoma")])[0] == {}


def test_a_busy_saturday_reads_every_listing(board):
    # 150 games are 300 markets; the read stopped at 200.
    _, asked = board([_game("Oklahoma Sooners", "OU", "SMU Mustangs", "SMU")], [])
    assert asked[0] == ("", "KXNCAAMBGAME", 1000)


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
def test_a_row_with_only_display_names_and_codes_is_matched_by_the_display_names_start(monkeypatch, game, listing):
    """The old payload shape: the school is a whole-word start of ESPN's display name, and Kalshi's codes are learned."""
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "0")
    monkeypatch.setattr(markets, "_search_kalshi", lambda *a, series_ticker=None, **k: [_listing("26DEC22", *listing)] if series_ticker else [])
    monkeypatch.setattr(markets, "_fetch_all_schedules", lambda *a, **k: ([_old_game(*game)], []))
    data = markets.get_todays_markets({"params": {"sport": "cbb", "date": "2026-12-22", "view": "board"}})["data"]
    assert [row["away_ticker"] for row in data["moneyline_board"]] == [f"{_listing('26DEC22', *listing)['event_ticker']}-{listing[0]}"]
    assert not any("not used for it" in w for w in data.get("warnings") or [])
