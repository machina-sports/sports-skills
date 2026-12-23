"""A team whose name another league has too: its schedule names that team's games of today and yesterday.

"Did the Kings win last night?" was answered from the NBA schedule: Sacramento did not play. The Los Angeles Kings had
won 9-3 in the NHL.
"""

import importlib

import pytest

from sports_skills import _espn_base, mlb, nba, nfl, nhl
from tests.test_college_other_team_games import game

PAIRS = [
    (nba, "23", "hockey/nhl", "8", "Los Angeles Kings", "NHL"),
    (nhl, "8", "basketball/nba", "23", "Sacramento Kings", "NBA"),
    (nfl, "29", "hockey/nhl", "26", "Florida Panthers", "NHL"),
    (nhl, "26", "football/nfl", "29", "Carolina Panthers", "NFL"),
    (nfl, "20", "hockey/nhl", "28", "Winnipeg Jets", "NHL"),
    (nhl, "28", "football/nfl", "20", "New York Jets", "NFL"),
    (nhl, "13", "baseball/mlb", "13", "Texas Rangers", "MLB"),
    (mlb, "13", "hockey/nhl", "13", "New York Rangers", "NHL"),
    (nfl, "22", "baseball/mlb", "24", "St. Louis Cardinals", "MLB"),
    (mlb, "24", "football/nfl", "22", "Arizona Cardinals", "NFL"),
    (nfl, "19", "baseball/mlb", "26", "San Francisco Giants", "MLB"),
    (mlb, "26", "football/nfl", "19", "New York Giants", "NFL"),
]


@pytest.fixture
def espn(monkeypatch):
    """ESPN: ``other`` is the page of any other team, ``asked`` the reads of teams outside ``own``."""
    state = {"own": None, "asked": [], "other": {"events": [game("7", -1, teams=("8", "30"))]}}

    def request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        if (sport_path, resource) != state["own"]:
            state["asked"].append((sport_path, resource, max_retries))
            if isinstance(state["other"], Exception):
                raise state["other"]
            return state["other"]
        own = resource.split("/")[1]
        return {"team": {"id": own, "displayName": "Own"}, "events": [game("1", -3, teams=(own, "99")), game("2", 6, teams=(own, "99"))]}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    for module in (nba, nhl, nfl, mlb):
        monkeypatch.setattr(importlib.import_module(f"{module.__name__}._connector"), "espn_request", request)
    return state


def schedule(espn, module, team_id):
    espn["own"] = (importlib.import_module(f"{module.__name__}._connector").SPORT_PATH, f"teams/{team_id}/schedule")
    result = module.get_team_schedule(team_id=team_id)
    assert result["status"] is True, result
    return result["data"]


@pytest.mark.parametrize("module, team_id, path, other_id, name, league", PAIRS)
def test_the_namesakes_game_of_yesterday_is_named(espn, module, team_id, path, other_id, name, league):
    other = schedule(espn, module, team_id)["other_team_games"]
    assert espn["asked"] == [(path, f"teams/{other_id}/schedule", 0)]
    assert (other["team"], other["sport"]) == (f"the {name} ({league})", league)
    assert [row["result"] for row in other["games"]] == ["Team 8 beat Team 30 20-10"]
    assert other["note"] == (
        f"What the {name} ({league}) play today or played yesterday. This schedule is not about them: when the question "
        f'says only "{name.split()[-1]}", answer with this too.'
    )


def test_a_namesake_that_could_not_be_read_is_named(espn):
    espn["other"] = TimeoutError()
    other = schedule(espn, nba, "23")["other_team_games"]
    assert other["games"] == [] and other["team"] == "the Los Angeles Kings (NHL)"
    assert "The games of the Los Angeles Kings (NHL) today or yesterday could not be read" in other["note"]


def test_a_name_of_one_league_costs_no_read(espn):
    assert "other_team_games" not in schedule(espn, nba, "2")
    assert espn["asked"] == []
