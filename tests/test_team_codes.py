"""A team by its code, through ESPN's own transport: the league's list decides, ESPN's lookup gets the rest.

``fixtures/espn_team_lists.json`` holds the seven team lists ESPN's ``teams`` endpoint returned
(id, abbreviation, location, name, displayName, shortDisplayName).
"""

import collections
import importlib
import io
import json
import pathlib
import re
import urllib.error

import pytest

from sports_skills import _espn_base, nba, nfl, nhl

LISTS = json.loads((pathlib.Path(__file__).parent / "fixtures" / "espn_team_lists.json").read_text())
FIELDS = ("id", "abbreviation", "location", "name", "displayName", "shortDisplayName")
MODULES = {
    "basketball/nba": "nba", "football/nfl": "nfl", "hockey/nhl": "nhl", "baseball/mlb": "mlb",
    "basketball/wnba": "wnba", "football/college-football": "cfb", "basketball/mens-college-basketball": "cbb",
}


def _teams_reply(path):
    teams = [{"team": dict(zip(FIELDS, row))} for row in LISTS[path]]
    return json.dumps({"sports": [{"leagues": [{"teams": teams}]}]}).encode()


class _Reply(io.BytesIO):
    headers = {}


@pytest.fixture
def espn(monkeypatch):
    """ESPN at ``urllib.request.urlopen``. ``espn["teams"]`` replaces the team list's body, or raises."""
    state = {"asked": [], "teams": None, "table": None}
    # ESPN's own lookup takes a team's id or its listed abbreviation.
    known = {(path.split("/")[1], code) for path, rows in LISTS.items() for row in rows for code in row[:2]}

    def urlopen(request, timeout=None, context=None):
        url = request.full_url
        state["asked"].append(url)
        if "/statistics/byteam" in url:
            return _Reply(json.dumps(state["table"]).encode())
        listing = re.search(r"/sports/(\w+)/([\w-]+)/teams\?", url)
        if listing:
            if isinstance(state["teams"], Exception):
                raise state["teams"]
            return _Reply(state["teams"] if state["teams"] is not None else _teams_reply("/".join(listing.groups())))
        pattern = r"/leagues/([\w-]+)/.*?teams/([^/?]+)" if "core.api" in url else r"/sports/\w+/([\w-]+)/teams/([^/?]+)"
        league, team = re.search(pattern, url).groups()
        if (league, team) not in known:
            body = b'{"error": {"message": "Team not available for given id", "code": 400}}'
            raise urllib.error.HTTPError(url, 400, "Bad Request", {}, io.BytesIO(body))
        return _Reply(b'{"splits": {"categories": []}, "events": []}')

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    monkeypatch.setattr(type(_espn_base._espn_rate_limiter), "acquire", lambda *a, **kw: None)
    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    return state


def _team_requests(state):
    return [url for url in state["asked"] if "/teams?" not in url]


def test_every_listed_abbreviation_and_league_code_finds_its_team(espn):
    checked = 0
    for path, rows in LISTS.items():
        by_code = collections.defaultdict(set)
        for row in rows:
            by_code[row[1].casefold()].add(row[0])
        for code, ids in by_code.items():
            found, error = _espn_base.espn_team_id(path, code.upper())
            if len(ids) == 1:
                assert (found, error) == (next(iter(ids)), None), (path, code)
            else:  # Two schools write OSU: neither is picked.
                assert found is None and error["message"].startswith("No single"), (path, code)
            checked += 1
        for alias, code in _espn_base._TEAM_CODE_ALIASES.get(path, {}).items():
            assert alias not in by_code, (path, alias)
            assert _espn_base.espn_team_id(path, alias.upper()) == (next(iter(by_code[code])), None)
            checked += 1
    assert checked > 1200
    assert sum(len(aliases) for aliases in _espn_base._TEAM_CODE_ALIASES.values()) == 21


@pytest.mark.parametrize("path, text, team_id", [
    ("football/college-football", "TROY", "2653"),  # also the location of another school
    ("basketball/nba", "GSW", "9"),
    ("football/nfl", "SFO", "25"),
    ("baseball/mlb", "SFG", "26"),
])
def test_an_abbreviation_comes_before_names_and_places(espn, path, text, team_id):
    assert _espn_base.espn_team_id(path, text) == (team_id, None)


@pytest.mark.parametrize("module, code", [(nba, "NYJ"), (nhl, "LAL"), (nfl, "SFG")])
def test_another_leagues_code_is_left_to_espn_which_refuses_it(espn, module, code):
    """The first two letters were tried: NYJ gave the Knicks' 82 games, SFG the 49ers."""
    for read in (module.get_team_stats, module.get_team_schedule):
        espn["asked"].clear()
        result = read(team_id=code)
        assert result["status"] is False
        assert _team_requests(espn) and all(f"/teams/{code}/" in url for url in _team_requests(espn))


@pytest.mark.parametrize("text", ["WAS", "PHO", "was"])
def test_a_code_espn_takes_itself_still_reaches_it(espn, text):
    """ESPN's stats lookup takes WAS and PHO, which its team list writes WSH and PHX."""
    assert _espn_base.espn_team_id("basketball/nba", text) == (text, None)


@pytest.mark.parametrize("text", ["Los Angeles", "LA", "la"])
def test_a_city_with_two_teams_is_not_one_of_them(espn, text):
    """ESPN's location for the Clippers is "LA" and for the Lakers "Los Angeles"."""
    found, error = _espn_base.espn_team_id("basketball/nba", text)
    assert found is None and error["message"].startswith("No single NBA team")
    assert _espn_base.espn_team_id("hockey/nhl", text) == ("8", None)  # the Kings' abbreviation


BROKEN_LISTS = [b"[]", b"null", b"{}", b'{"sports": []}', b'{"sports": [{"leagues": [{"teams": [{"team": {}}]}]}]}',
                b"<html>", urllib.error.HTTPError("x", 503, "down", {}, io.BytesIO(b""))]


@pytest.mark.parametrize("body", BROKEN_LISTS)
def test_without_a_readable_team_list_a_code_or_id_goes_to_espn_and_a_name_is_not_called_unknown(espn, body):
    espn["teams"] = body
    for team, asked in (("GS", "/teams/GS/"), ("9", "/teams/9/")):
        espn["asked"].clear()
        _espn_base._cache.clear()
        assert nba.get_team_stats(team_id=team)["status"] is True
        assert asked in _team_requests(espn)[0]
    for read in (nba.get_team_stats, nba.get_team_schedule):
        espn["asked"].clear()
        _espn_base._cache.clear()
        result = read(team_id="Golden State Warriors")
        assert result["status"] is False
        assert result["message"].startswith("ESPN's NBA team list could not be read")
        assert _team_requests(espn) == []


@pytest.mark.parametrize("league", sorted(MODULES.values()))
def test_every_league_reads_its_team_by_code(espn, league):
    module = importlib.import_module(f"sports_skills.{league}")
    path = next(p for p, name in MODULES.items() if name == league)
    row = next(r for r in LISTS[path] if sum(x[1] == r[1] for x in LISTS[path]) == 1)
    module.get_team_stats(team_id=row[1])
    assert f"/teams/{row[0]}/statistics" in _team_requests(espn)[0]


def _table(values):
    def row(team_id, value):
        split = {"name": "offensive", "splitId": "0", "values": [value], "totals": [str(value)]}
        return {"team": {"id": team_id, "displayName": f"Team {team_id}"}, "categories": [split]}

    return {"categories": [{"name": "offensive", "names": ["avgPoints"]}], "teams": [row(str(i), v) for i, v in enumerate(values)]}


@pytest.mark.parametrize("module, stat, total", [
    ("mlb", "runs_per_game", "runs"), ("nfl", "sacks_per_game", "sacks"), ("nhl", "penalty_minutes_per_game", "penalty_minutes"),
])
def test_a_season_total_is_not_given_as_a_per_game_rate(espn, module, stat, total):
    """runs_per_game gave the Cubs' 850 runs."""
    result = importlib.import_module(f"sports_skills.{module}").get_team_rankings(stat=stat)
    assert result["status"] is False
    assert f"use stat '{total}'" in result["message"]
    assert espn["asked"] == []


def test_a_per_game_rate_may_be_asked_for_by_that_name(espn):
    espn["table"] = _table([110.0, 118.8])
    result = nba.get_team_rankings(stat="points_per_game")
    assert [row["value"] for row in result["data"]["teams"]] == ["118.8", "110.0"]


def _broken_tables():
    yield None
    yield []
    yield {}
    yield {**_table([1.0]), "categories": []}
    table = _table([1.0, 2.0])
    table["teams"][1]["categories"][0]["values"] = [None]
    yield table
    table = _table([1.0, 2.0])
    table["teams"][1]["categories"][0]["values"] = []
    yield table
    table = _table([1.0, 2.0])
    del table["teams"][1]["categories"]
    yield table
    table = _table([1.0, 2.0])
    table["teams"][1]["categories"] = []
    yield table


@pytest.mark.parametrize("table", list(_broken_tables()))
def test_a_table_that_cannot_be_read_says_so_and_is_read_again(espn, table):
    """A team left out had made 29 teams the league; {} said ESPN has no points per game."""
    espn["table"] = table
    for _ in range(2):
        result = nba.get_team_rankings(stat="points")
        assert result["status"] is False
        assert result["message"] == "ESPN's team points per game table could not be read."
    if not (table or {}).get("teams"):  # a reply with no team in it is not kept
        assert len(espn["asked"]) == 2


def test_hockey_main_numbers_leave_out_espns_goal_differential():
    """ESPN's "-2.00 (21st)" sat beside 99 goals for and 113 against."""
    stats = [
        {"name": "goalDifferential", "displayName": "Goal Differential", "value": -2.0, "displayValue": "-2.00"},
        {"name": "avgGoals", "displayName": "Goals For per Game", "value": 2.91, "displayValue": "2.91"},
    ]
    result = _espn_base.normalize_team_stats({"splits": {"categories": [{"displayName": "Offensive", "stats": stats}]}},
                                             "hockey/nhl")
    assert result["key_stats"] == {"Goals For per Game": "2.91"}

