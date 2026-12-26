"""get_game_lines for a college school: "State" spelled as Kalshi writes it, and the school named, not its namesake.

The Kalshi replies are the public line boards of Dec 22, 2026, cut to a few games and to the market
fields read, and served at the real transport.
"""

import copy
import io
import json
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from sports_skills import _espn_base, cfb, markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as markets_connector

REPLIES = json.loads((Path(__file__).parent / "fixtures" / "kalshi_college_line_schools.json").read_text())
NOT_OPEN = (
    "Kalshi's line for this request is not open yet, and no other lookup has it: say so."
    " This is about the spread and the total only: the game's winner can have a price already, in get_todays_markets for its date."
)


#: ESPN's display name, location and nickname, as its team lists gave them on Dec 22, 2026.
ESPN_TEAMS = [
    ("Washington Huskies", "Washington", "Washington"),
    ("Washington State Cougars", "Washington State", "Washington St"),
    ("Arizona Wildcats", "Arizona", "Arizona"),
    ("Arizona State Sun Devils", "Arizona State", "Arizona St"),
    ("Michigan Wolverines", "Michigan", "Michigan"),
    ("Central Michigan Chippewas", "Central Michigan", "C Michigan"),
    ("San Diego State Aztecs", "San Diego State", "San Diego St"),
    ("San José State Spartans", "San José State", "San José St"),
    ("USC Trojans", "USC", "USC"),
    ("Long Island University Sharks", "Long Island University", "Long Island"),
    ("Miami Hurricanes", "Miami", "Miami"),
    ("Miami (OH) RedHawks", "Miami (OH)", "Miami OH"),
    ("Pennsylvania Quakers", "Pennsylvania", "Penn"),
    # ESPN gives two schools the place name "Troy", and two "Charlotte".
    ("Troy Trojans", "Troy", "Troy"),
    ("Troy Vikings", "Troy", "Troy Vkgs"),
    ("Louisiana Ragin' Cajuns", "Louisiana", "Louisiana"),
    ("Jacksonville State Gamecocks", "Jacksonville State", "Jax State"),
    ("Duke Blue Devils", "Duke", "Duke"),
    ("Marshall Thundering Herd", "Marshall", "Marshall"),
]

#: ESPN's name for each bowl, its start, and the two teams, as its page of bowls gave them on Dec 23, 2026.
BOWLS = [
    ("AWM New Orleans Bowl", "2026-12-23T19:00Z", "Louisiana Ragin' Cajuns", "Jacksonville State Gamecocks"),
    ("68 Ventures Bowl", "2026-12-26T20:30Z", "Marshall Thundering Herd", "Central Michigan Chippewas"),
    ("The Onion Holiday Bowl", "2026-12-29T01:00Z", "Duke Blue Devils", "Arizona Wildcats"),
    ("Sheraton Hawai\u02bbi Bowl", "2026-12-25T01:00Z", "Arizona State Sun Devils", "Washington Huskies"),
    ("Liberty Mutual Music City Bowl", "2026-12-30T22:30Z", "Penn State Nittany Lions", "Kentucky Wildcats"),
    ("AutoZone Liberty Bowl", "2027-01-03T01:00Z", "Iowa State Cyclones", "LSU Tigers"),
]


def espn_bowls():
    def side(name, home_away):
        school, _, mascot = name.rpartition(" ")
        return {"homeAway": home_away, "team": {"displayName": name, "location": school, "name": mascot}}

    return {
        "season": {"year": 2026, "type": 3},
        "week": {"number": 1},
        "events": [
            {
                "id": str(i),
                "name": f"{away} at {home}",
                "date": start,
                "competitions": [
                    {
                        "date": start,
                        "neutralSite": True,
                        "notes": [{"type": "event", "headline": bowl}],
                        "status": {"type": {"name": "STATUS_SCHEDULED"}},
                        "competitors": [side(home, "home"), side(away, "away")],
                    }
                ],
            }
            for i, (bowl, start, away, home) in enumerate(BOWLS)
        ],
    }


class Page(io.BytesIO):
    headers = {}


#: The team lists read from ESPN by the test that runs.
espn_reads = []


def espn_teams():
    teams = [
        {"team": {"id": str(i), "displayName": name, "location": school, "nickname": short}}
        for i, (name, school, short) in enumerate(ESPN_TEAMS)
    ]
    return {"sports": [{"leagues": [{"teams": teams}]}]}


@pytest.fixture
def board(monkeypatch):
    """Serve the saved reply for each series at the real transport; the dict may be edited, the series asked are kept."""
    replies = copy.deepcopy(REPLIES)
    asked = []
    espn_reads.clear()

    def urlopen(request, timeout=None, context=None):
        assert request.get_method() == "GET"
        if urlparse(request.full_url).hostname in _espn_base._SITE_API_HOSTS:
            espn_reads.append(request.full_url)
            if "/scoreboard" in request.full_url:
                if isinstance(replies.get("bowls"), Exception):
                    raise replies["bowls"]
                return Page(json.dumps(espn_bowls()).encode())
            if isinstance(replies.get("espn"), Exception):
                raise replies["espn"]
            return Page(json.dumps(replies["espn"] if "espn" in replies else espn_teams()).encode())
        series = parse_qs(urlparse(request.full_url).query)["series_ticker"][0]
        asked.append(series)
        return Page(json.dumps(replies.get(series, {"cursor": "", "events": []})).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr(kalshi._rate_limiter, "acquire", lambda: None)
    monkeypatch.delenv("SPORTS_SKILLS_REPLAY", raising=False)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(type(_espn_base._espn_rate_limiter), "acquire", lambda _self: None)
    monkeypatch.setattr(_espn_base.time, "sleep", lambda _seconds: None)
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


NO_LINE = {
    "status": True,
    "message": NOT_OPEN + " dates_listed has the game dates that have lines; the others open a few days ahead at most.",
}


@pytest.mark.parametrize(
    "sport, query, date",
    [
        # Each named another school's game, made of words from both sides, where "State" alone found none.
        ("cfb", "Washington State", None),  # Arizona St. vs Washington
        ("cfb", "Washington State", "2026-12-22"),
        ("cfb", "Louisiana State", None),  # Louisiana vs Jacksonville St.
        ("cbb", "Kansas State", None),  # Indiana St. vs Kansas
        ("cbb", "Missouri State", None),  # Chicago St. vs Missouri
        ("cbb", "Idaho State", None),  # Idaho vs Arizona St.
        ("cbb", "New Mexico State", None),  # New Mexico vs Boise St.
        ("cbb", "Tennessee State", None),  # Furman vs East Tennessee St.
        ("cbb", "Louisiana State", None),  # Jackson St. vs Louisiana Tech
    ],
)
def test_a_state_school_not_listed_is_not_found_in_another_game(board, sport, query, date):
    result = markets.get_game_lines(sport=sport, query=query, line="total", date=date)
    lines = {"sport": sport, "kalshi": [], "lines_shown": 0, "lines_listed": 0, "dates_listed": []}
    assert result == {**NO_LINE, "data": lines}
    assert len(board[1]) == 1


@pytest.mark.parametrize(
    "sport, query, expected",
    [
        ("cbb", "East Tennessee State", ["26DEC22FURETSU"]),
        ("cfb", "Washington at Arizona State", ["26DEC22ASUWASH"]),
        ("cfb", "Washington @ Arizona State", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona State @ Washington", ["26DEC22ASUWASH"]),
        ("cfb", "Washington@Arizona State", ["26DEC22ASUWASH"]),
        # Washington St. does not play Arizona: each side asked is a whole side.
        ("cfb", "Washington State vs Arizona", []),
        ("cfb", "Washington State @ Arizona", []),
    ],
)
def test_a_state_school_is_a_whole_side_of_its_game(board, sport, query, expected):
    found, _ = games(sport, query)
    assert found == expected
    assert len(board[1]) == 1


def test_state_alone_is_read_as_written(board):
    """No school is named: the games with "State" in them, Kalshi's Cal State ones, not every "St." school."""
    found, result = games("cbb", "State")
    assert found == ["26DEC22CSBUSD", "26DEC22GRAUNCSF", "26DEC22NDSUCSN"]
    assert result["data"]["lines_listed"] == 48 and result["data"]["dates_listed"] == ["2026-12-22"]
    assert len(board[1]) == 1


def test_two_state_schools_are_both_sides(board):
    """Mississippi Valley St. vs Ohio St. is that game, not one of Ohio St. against San Diego St."""
    assert games("cbb", "Mississippi Valley State vs Ohio State")[0] == ["26DEC22MVSUOSU"]
    assert games("cbb", "San Diego State vs Ohio State")[0] == []
    assert games("cbb", "Valley State vs Ohio State")[0] == []


def test_a_state_school_not_listed_gives_the_words_as_written(board):
    """Without San Diego St.'s game, "San Diego State" is answered as before: the game of San Diego."""
    replies, asked = board
    replies["KXNCAAMBTOTAL"]["events"] = [e for e in replies["KXNCAAMBTOTAL"]["events"] if "LIUSDSU" not in e["event_ticker"]]
    found, result = games("cbb", "San Diego State")
    assert found == ["26DEC22CSBUSD"] and result["data"]["dates_listed"] == ["2026-12-22"]
    assert len(asked) == 1


def test_a_list_not_read_is_not_asked_again(board, monkeypatch):
    asked = []

    def urlopen(request, timeout=None, context=None):
        asked.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 500, "Server Error", {}, io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    result = markets.get_game_lines(sport="cbb", query="Kansas State", line="total")
    assert result["status"] is False and result["data"]["listing_gaps"] == {"failed": ["KXNCAAMBTOTAL failed: HTTP 500 from api.elections.kalshi.com"]}
    assert len(asked) == 1


@pytest.mark.parametrize(
    "sport, query, expected",
    [
        # One school is not both names: each gave the "St." school's game, against a third school.
        ("cfb", "Arizona State vs Arizona", []),
        ("cfb", "Arizona vs Arizona State", []),
        ("cfb", "Arizona at Arizona State", []),
        ("cfb", "Arizona State at Arizona", []),
        ("cfb", "Arizona @ Arizona State", []),
        ("cfb", "Arizona State @ Arizona", []),
        ("cbb", "Michigan State vs Michigan", []),
        ("cbb", "Michigan at Michigan State", []),
        ("cbb", "Michigan State @ Michigan", []),
        ("cbb", "Ohio State vs Ohio", []),
        ("cbb", "Ohio @ Ohio State", []),
        ("cbb", "Florida State vs Florida", []),
        ("cbb", "Florida at Florida State", []),
        ("cbb", "Washington State vs Washington", []),
        ("cbb", "Washington @ Washington State", []),
        ("cbb", "Penn State vs Penn", []),
        ("cbb", "Penn at Penn State", []),
        # Answered from the words as written: San Diego's game, as before.
        ("cbb", "San Diego State vs San Diego", ["26DEC22CSBUSD"]),
        ("cbb", "San Diego @ San Diego State", ["26DEC22CSBUSD"]),
        # A word of the other side is not that side.
        ("cbb", "Ohio State vs Valley", []),
        ("cbb", "Valley at Ohio State", []),
        ("cbb", "Ohio State vs Mississippi", []),
        ("cbb", "Mississippi @ Ohio State", []),
        # One school named twice is not a game of two.
        ("cbb", "Ohio State vs Ohio State", []),
        ("cbb", "Ohio State @ Ohio St.", []),
        ("cbb", "Michigan State vs Oak", []),
        ("cbb", "Oak @ Michigan State", []),
    ],
)
def test_a_pair_with_a_state_school_is_the_two_schools_of_the_game(board, sport, query, expected):
    found, result = games(sport, query)
    assert found == expected
    if not expected:
        assert result == {**NO_LINE, "data": {"sport": sport, "kalshi": [], "lines_shown": 0, "lines_listed": 0, "dates_listed": []}}
    assert len(board[1]) == 1


def test_state_alone_is_not_rewritten():
    assert markets_connector._kalshi_school_spelling("State") == ("State", [])
    assert markets_connector._kalshi_school_spelling("Ohio State @ State") == ("Ohio St. @ State", ["Ohio St."])


def test_a_pair_names_two_schools(board):
    """A title naming one school on both sides is no game of that school against itself."""
    replies, _ = board
    for event in replies["KXNCAAMBTOTAL"]["events"]:
        if event["event_ticker"].endswith("EWUWSU"):
            event["title"] = "Washington St. vs Washington St.: Point Total"
    assert games("cbb", "Washington State vs Washington State")[0] == []
    assert games("cbb", "Washington State vs Eastern Washington")[0] == []


@pytest.mark.parametrize(
    "sport, query, expected",
    [
        # A school asked with its mascot found no line, and the reply said none was open.
        ("cfb", "Washington Huskies", ["26DEC22ASUWASH"]),
        ("cfb", "washington huskies", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona State Sun Devils", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona Wildcats", ["26DEC28DUKEARIZ"]),
        # Kalshi has ESPN's place name here, not its nickname "C Michigan".
        ("cfb", "Central Michigan Chippewas", ["26DEC26MRSHCMU"]),
        ("cbb", "San Diego State Aztecs", ["26DEC22LIUSDSU"]),
        ("cbb", "San Jose State Spartans", ["26DEC22UCSDSJSU"]),
        ("cbb", "USC Trojans", ["26DEC22WMUUSC"]),
        # Kalshi's "LIU" is ESPN's "Long Island University".
        ("cbb", "Long Island University Sharks", ["26DEC22LIUSDSU"]),
        ("cfb", "Arizona State Sun Devils vs Washington Huskies", ["26DEC22ASUWASH"]),
        ("cfb", "Washington Huskies vs Arizona State", ["26DEC22ASUWASH"]),
        ("cfb", "Arizona State at Washington Huskies", ["26DEC22ASUWASH"]),
        # Not another school's game: Kalshi lists Central and Western Michigan, Washington St. and Duke vs Arizona.
        ("cbb", "Michigan Wolverines", []),
        ("cbb", "Washington Huskies", []),
        ("cbb", "Pennsylvania Quakers", []),
        ("cfb", "Washington Huskies vs Arizona Wildcats", []),
    ],
)
def test_a_school_asked_with_its_mascot_is_that_school(board, sport, query, expected):
    found, result = games(sport, query)
    assert found == expected
    assert result["message"].startswith(NOT_OPEN) is (expected == [])


def test_miami_is_miami_florida(board):
    replies, _ = board
    event = replies["KXNCAAFTOTAL"]["events"][0]
    event["title"] = "Miami (FL) vs Utah: Total Points"
    assert games("cfb", "Miami Hurricanes")[0] == [event["event_ticker"].partition("-")[2]]
    assert games("cfb", "Miami (OH) RedHawks")[0] == []


def test_a_date_still_applies_to_a_school_asked_with_its_mascot(board):
    found, result = games("cfb", "Washington Huskies", date="2026-12-23")
    assert found == [] and result["data"]["dates_listed"] == ["2026-12-22"]


def test_two_schools_of_one_place_are_told_apart(board):
    replies, _ = board
    event = replies["KXNCAAFTOTAL"]["events"][0]
    event["title"] = "Troy vs Arkansas St.: Total Points"
    assert games("cfb", "Troy Trojans")[0] == [event["event_ticker"].partition("-")[2]]
    assert games("cfb", "Troy Vikings")[0] == []


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timed out"),
        urllib.error.URLError("no route"),
        urllib.error.HTTPError("https://site.api.espn.com", 500, "Server Error", {}, io.BytesIO(b"{}")),
        urllib.error.HTTPError("https://site.api.espn.com", 429, "Too Many Requests", {}, io.BytesIO(b"{}")),
    ],
    ids=["timeout", "no route", "500", "429"],
)
def test_espns_team_list_is_tried_once(board, error):
    board[0]["espn"] = error
    found, result = games("cfb", "Washington Huskies")
    assert found == [] and result["message"].startswith(NOT_OPEN)
    assert len(espn_reads) == 1


@pytest.mark.parametrize(
    "reply",
    [
        None,
        [],
        {},
        {"sports": None},
        {"sports": [None]},
        {"sports": [{"leagues": [None]}]},
        {"sports": [{"leagues": [{"teams": [None, {"team": None}, {"team": {"id": "1"}}]}]}]},
        {"sports": [{"leagues": [{"teams": [{"team": {"id": "1", "displayName": "Washington Huskies", "location": None}}]}]}]},
        {"sports": [{"leagues": [{"teams": [{"team": {"id": "1", "displayName": "Washington Huskies", "location": {}, "nickname": 7}}]}]}]},
    ],
    ids=["null", "list", "empty", "no sports", "null sport", "null league", "null teams", "no school name", "odd school name"],
)
def test_an_unreadable_team_list_leaves_the_reply_as_before(board, reply):
    board[0]["espn"] = reply
    for _ in range(2):
        found, result = games("cfb", "Washington Huskies")
        assert found == [] and result["message"].startswith(NOT_OPEN)
    # The list is read well a moment later: a reply that could not be read was not kept, for anyone.
    del board[0]["espn"]
    assert len(cfb.get_teams()["data"]["teams"]) == len(ESPN_TEAMS)
    assert games("cfb", "Washington Huskies")[0] != []


def test_espns_nickname_finds_a_game_its_place_name_does_not(board):
    event = board[0]["KXNCAAFTOTAL"]["events"][0]
    event["title"] = "Penn vs Brown: Total Points"
    assert games("cfb", "Pennsylvania Quakers")[0] == [event["event_ticker"].partition("-")[2]]


@pytest.mark.parametrize(
    "query, expected",
    [
        # Kalshi names the two schools, never the bowl: "New Orleans Bowl" was told its line was not open yet.
        ("New Orleans Bowl", ["26DEC23ULLJVST"]),
        ("the new orleans bowl", ["26DEC23ULLJVST"]),
        ("2026 New Orleans Bowl", ["26DEC23ULLJVST"]),
        ("AWM New Orleans Bowl game", ["26DEC23ULLJVST"]),
        ("68 Ventures Bowl", ["26DEC26MRSHCMU"]),
        ("Holiday Bowl", ["26DEC28DUKEARIZ"]),
        ("Hawaii Bowl", ["26DEC22ASUWASH"]),
        ("Hawai'i Bowl", ["26DEC22ASUWASH"]),
        # Two bowls whose lines are not open: one's sponsor is the other's name.
        ("Music City Bowl", []),
        ("Liberty Bowl", []),
    ],
)
def test_a_bowl_asked_by_its_name_is_its_two_schools(board, query, expected):
    found, result = games("cfb", query)
    assert found == expected
    assert (NOT_OPEN in result["message"]) is (expected == [])


def test_a_bowl_with_a_schools_name_says_whose_game_it_is(board):
    # Liberty plays elsewhere: "Liberty bowl game" was told that its line is not open.
    message = games("cfb", "Liberty bowl game")[1]["message"]
    assert message.startswith("This is the bowl called 'Liberty bowl game', Iowa State Cyclones vs LSU Tigers;")
    assert "ask with the school's name alone" in message
    assert "This is the bowl" not in games("cfb", "Arizona")[1]["message"]


def test_a_bowl_keeps_the_date_asked(board):
    assert games("cfb", "New Orleans Bowl", date="2026-12-23")[0] == ["26DEC23ULLJVST"]
    found, result = games("cfb", "New Orleans Bowl", date="2026-12-24")
    assert found == [] and result["data"]["dates_listed"] == ["2026-12-23"]


@pytest.mark.parametrize("query", ["Lemon Bowl", "Bowl", "bowl games"])
def test_a_name_that_is_not_one_bowl_is_never_told_its_line_is_not_open(board, query):
    found, result = games("cfb", query)
    assert found == [] and result["status"] is True
    assert result["message"].startswith("Kalshi names the two schools of a bowl, not the bowl")
    assert NOT_OPEN not in result["message"]


def test_a_page_of_bowls_that_cannot_be_read_says_to_ask_by_school(board):
    replies, _ = board
    replies["bowls"] = TimeoutError("timed out")
    found, result = games("cfb", "New Orleans Bowl")
    assert found == [] and result["status"] is True
    assert result["message"].startswith("Kalshi names the two schools of a bowl, not the bowl")


def test_the_page_of_bowls_is_read_only_for_a_bowl(board):
    games("cfb", "Arizona")
    games("cbb", "New Orleans Bowl")
    assert not [url for url in espn_reads if "/scoreboard" in url]
