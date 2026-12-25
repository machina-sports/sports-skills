"""Every team of every league is found by the names people use, in every lookup that takes a team."""

import collections
import importlib
import inspect

import pytest

from sports_skills import _espn_base
from tests import team_name_sweep as sweep


@pytest.mark.parametrize("league,lookup", [(league, lookup) for league, lookups in sweep.LOOKUPS.items() for lookup in lookups])
def test_every_name_of_every_team_is_found(monkeypatch, league, lookup):
    asked = sweep.install(monkeypatch.setattr)
    assert sweep.failures(league, lookup, asked) == []


def test_every_function_that_takes_a_team_is_in_the_sweep():
    missing = []
    for league in sweep.TEAMS:
        module = importlib.import_module(f"sports_skills.{league}")
        for name, read in inspect.getmembers(module, inspect.isfunction):
            takes_team = {"team", "team_id", "team_a_id"} & set(inspect.signature(read).parameters)
            if takes_team and sweep.SAME_STEP.get(name, name) not in sweep.LOOKUPS[league]:
                missing.append((league, name))
    assert missing == []


def test_a_name_that_teams_of_two_leagues_share_is_known_as_shared():
    leagues = collections.defaultdict(set)
    for league in ("nfl", "nba", "wnba", "nhl", "mlb"):
        for team in sweep.TEAMS[league]:
            leagues[team["name"].casefold()].add(league)
    shared = {name for name, where in leagues.items() if len(where) > 1}
    assert shared == {"kings", "panthers", "jets", "rangers", "cardinals", "giants"}


@pytest.mark.parametrize("path,nicknames", _espn_base._TEAM_NICKNAMES.items())
def test_every_written_nickname_names_a_team_that_exists(path, nicknames):
    teams = next(teams for league, teams in sweep.TEAMS.items() if sweep.PATHS[league] == path)
    known = {team[field] for team in teams for field in ("displayName", "shortDisplayName", "name", "location")}
    assert [said for said, team in nicknames.items() if team not in known] == []
