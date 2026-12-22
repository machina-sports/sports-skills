"""get_game_lines for a college school: "State" spelled as Kalshi writes it, and the school named, not its namesake.

The Kalshi replies are the public line boards of Dec 22, 2026, cut to a few games and to the market
fields read, and served at the real transport.
"""

import copy
import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from sports_skills import markets
from sports_skills.kalshi import _connector as kalshi

REPLIES = json.loads((Path(__file__).parent / "fixtures" / "kalshi_college_line_schools.json").read_text())
NOT_OPEN = "Kalshi's line for this request is not open yet, and no other lookup has it: say so."


class Page(io.BytesIO):
    headers = {}


@pytest.fixture
def board(monkeypatch):
    """Serve the saved reply for each series at the real transport; the dict may be edited, the series asked are kept."""
    replies = copy.deepcopy(REPLIES)
    asked = []

    def urlopen(request, timeout=None, context=None):
        assert request.get_method() == "GET"
        series = parse_qs(urlparse(request.full_url).query)["series_ticker"][0]
        asked.append(series)
        return Page(json.dumps(replies.get(series, {"cursor": "", "events": []})).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr(kalshi._rate_limiter, "acquire", lambda: None)
    monkeypatch.delenv("SPORTS_SKILLS_REPLAY", raising=False)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    kalshi._cache.clear()
    yield replies, asked
    kalshi._cache.clear()


def games(sport, query, **params):
    result = markets.get_game_lines(sport=sport, query=query, line="total", **params)
    return [event["event_ticker"].partition("-")[2] for event in result["data"]["kalshi"]], result


@pytest.mark.parametrize(
    "sport, query, expected",
    [
        # Kalshi writes "St.": "Arizona State" found no line while "Arizona St." had one.
        ("cfb", "Arizona State", ["26DEC22ASUWASH"]),
        ("cfb", "arizona state", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona St.", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona St", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona State vs Washington", ["26DEC22ASUWASH"]),
        ("cbb", "Ohio State", ["26DEC22MVSUOSU"]),
        ("cbb", "Mississippi Valley State", ["26DEC22MVSUOSU"]),
        ("cbb", "Michigan State", ["26DEC22OAKMSU"]),
        # "San Diego State" matched Cal State Bakersfield vs San Diego, on the "State" of Cal State.
        ("cbb", "San Diego State", ["26DEC22LIUSDSU"]),
        # Kalshi's own "State" is not rewritten.
        ("cbb", "Cal State Bakersfield", ["26DEC22CSBUSD"]),
    ],
)
def test_state_is_read_as_kalshi_writes_it(board, sport, query, expected):
    found, _ = games(sport, query)
    assert found == expected
    assert len(board[1]) == 1


@pytest.mark.parametrize(
    "sport, query, expected",
    [
        # "Arizona" gave Arizona St. vs Washington too, and "Ohio" gave Ohio St.'s game.
        ("cfb", "Arizona", ["26DEC28DUKEARIZ"]),
        ("cbb", "Ohio", ["26DEC23OHIORMU"]),
        ("cbb", "ohio", ["26DEC23OHIORMU"]),
        ("cbb", "San Diego", ["26DEC22CSBUSD"]),
        # "UC San Diego vs San Jose St." has every word of "San Diego St." too.
        ("cbb", "San Diego St.", ["26DEC22LIUSDSU"]),
        ("cbb", "San Diego St", ["26DEC22LIUSDSU"]),
        # No Washington game: Washington St. is another school, but Eastern Washington is still matched.
        ("cbb", "Washington", ["26DEC22EWUWSU"]),
        # No Michigan game: Michigan St. is another school; Central and Western Michigan are still matched.
        ("cbb", "Michigan", ["26DEC22CMUARK", "26DEC22WMUUSC"]),
        ("cfb", "Central Michigan", ["26DEC26MRSHCMU"]),
    ],
)
def test_the_school_named_is_the_one_given(board, sport, query, expected):
    found, _ = games(sport, query)
    assert found == expected


def test_the_school_named_has_its_own_dates(board):
    """Arizona's line is Dec 28's: Dec 22, Arizona St.'s day, has none for Arizona."""
    found, result = games("cfb", "Arizona", date="2026-12-22")
    assert found == [] and result["data"]["dates_listed"] == ["2026-12-28"]
    assert result["message"].startswith(NOT_OPEN)


def test_a_state_school_alone_is_not_the_line_of_its_namesake(board):
    replies, _ = board
    replies["KXNCAAFTOTAL"]["events"] = [e for e in replies["KXNCAAFTOTAL"]["events"] if "DUKEARIZ" not in e["event_ticker"]]
    found, result = games("cfb", "Arizona")
    assert found == [] and result["data"]["dates_listed"] == []
    assert result["message"].startswith(NOT_OPEN)


@pytest.mark.parametrize(
    "sport, query, expected",
    [
        ("nfl", "Arizona", ["26DEC27ARINO"]),
        ("nfl", "Arizona State", []),
        # Kalshi writes "Golden State" in full for the NBA.
        ("nba", "Golden State", ["26DEC22DALGSW", "26DEC25DENGSW"]),
    ],
)
def test_a_pro_team_is_matched_as_before(board, sport, query, expected):
    assert games(sport, query)[0] == expected


def test_without_a_name_every_game_is_given(board):
    found, _ = games("cbb", None)
    assert len(found) == len(REPLIES["KXNCAAMBTOTAL"]["events"])
