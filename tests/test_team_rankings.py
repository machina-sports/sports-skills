"""Every team of a league ranked by one stat, from the teams' own values."""

import importlib
import inspect
import json

import pytest

from sports_skills import _team_rankings, nba, nfl, nhl

LEAGUES = ("nfl", "nba", "wnba", "nhl", "mlb")
NAMES = ["totalPointsPerGame", "sacks", "netYardsPerGame"]


def _team(team_id, name, own, allowed):
    def split(split_id, values):
        return {"name": "passing", "splitId": split_id, "values": values, "totals": [str(v) for v in values],
                "ranks": ["1"] * len(values)}  # ESPN's own ranks are never read

    return {"team": {"id": team_id, "displayName": name}, "categories": [split("0", own), split("900", allowed)]}


@pytest.fixture
def espn(monkeypatch):
    asked = []
    table = {
        "requestedSeason": {"year": 2027, "displayName": "2026-27", "type": {"name": "Regular Season"}},
        "categories": [{"name": "passing", "names": NAMES}, {"name": "passing"}],
        "teams": [
            _team("25", "49ers", [30.5, 21, 392.2], [19.9, 35, 300.0]),
            _team("12", "Chiefs", [24.1, 20, 370.9], [17.1, 31, 310.0]),
            _team("2", "Bills", [30.5, 18, 380.0], [22.1, 40, 290.0]),
        ],
    }

    def fetch(url, **kwargs):
        asked.append(url)
        return json.dumps(table).encode(), None

    monkeypatch.setattr(_team_rankings, "_http_fetch", fetch)
    monkeypatch.setattr(_team_rankings, "_cache_get", lambda key: None)
    return asked


def _rows(result):
    assert result["status"] is True, result
    return [(row["rank"], row["team"], row["value"]) for row in result["data"]["teams"]]


def test_teams_are_ranked_by_their_own_values_and_a_tie_shares_its_place(espn):
    result = nfl.get_team_rankings(stat="points")
    assert _rows(result) == [(1, "49ers", "30.5"), (1, "Bills", "30.5"), (3, "Chiefs", "24.1")]
    assert result["data"]["stat"] == "points per game"
    assert result["data"]["order"] == "highest first"
    assert (result["data"]["season"], result["data"]["season_type"]) == ("2026-27", "Regular Season")
    assert "seasontype=2" in espn[0]


def test_what_a_team_allows_is_its_opponents_and_the_fewest_is_first(espn):
    result = nfl.get_team_rankings(stat="points_allowed")
    assert _rows(result) == [(1, "Chiefs", "17.1"), (2, "49ers", "19.9"), (3, "Bills", "22.1")]
    assert result["data"]["order"] == "lowest first"


def test_a_defenses_sacks_are_not_the_sacks_its_quarterback_took(espn):
    assert _rows(nfl.get_team_rankings(stat="sacks"))[0] == (1, "Bills", "40")
    assert _rows(nfl.get_team_rankings(stat="sacks_allowed"))[0] == (1, "Bills", "18")


@pytest.mark.parametrize("stat", ["Points Allowed", "points-allowed", "points allowed per game"])
def test_a_stat_may_be_written_in_words(espn, stat):
    assert _rows(nfl.get_team_rankings(stat=stat))[0] == (1, "Chiefs", "17.1")


def test_an_unknown_stat_lists_the_ones_there_are(espn):
    result = nba.get_team_rankings(stat="vibes")
    assert result["status"] is False
    assert "three_point_pct" in result["message"] and "points_allowed" in result["message"]
    assert espn == []


def test_a_stat_espn_left_out_is_not_a_ranking(espn):
    result = nfl.get_team_rankings(stat="third_down")
    assert result["status"] is False and "third-down" in result["message"]


@pytest.mark.parametrize("league", LEAGUES)
def test_the_first_line_names_every_stat(league):
    """The first line is all a reader of the tool list sees."""
    first = importlib.import_module(f"sports_skills.{league}").get_team_rankings.__doc__.splitlines()[0]
    for stat in _team_rankings.STATS[league]:
        assert stat in first


@pytest.mark.parametrize("league", LEAGUES)
def test_only_the_current_season_can_be_asked_for(league):
    """"2026" is last season to ESPN's NBA and NHL and this one to a reader, so a year ranked the wrong season."""
    lookup = importlib.import_module(f"sports_skills.{league}").get_team_rankings
    assert list(inspect.signature(lookup).parameters) == ["stat"]
    assert "current season" in lookup.__doc__.splitlines()[0]


def _hockey(team_id, name, games, shots, against):
    figures = {"general": [games], "offensive": [shots], "defensive": [against]}
    return {"team": {"id": team_id, "displayName": name},
            "categories": [{"name": n, "splitId": "0", "values": v, "totals": [str(x) for x in v]} for n, v in figures.items()]}


@pytest.fixture
def hockey(monkeypatch):
    table = {
        "categories": [{"name": "general", "names": ["games"]}, {"name": "offensive", "names": ["shotsTotal"]},
                       {"name": "defensive", "names": ["shotsAgainst"]}],
        "teams": [_hockey("18", "Sharks", 40, 1100, 1207), _hockey("19", "Blues", 38, 1140, 1026)],
    }
    monkeypatch.setattr(_team_rankings, "_http_fetch", lambda url, **kwargs: (json.dumps(table).encode(), None))
    monkeypatch.setattr(_team_rankings, "_cache_get", lambda key: None)
    return table


@pytest.mark.parametrize("stat,rows", [
    ("shots per game", [(1, "Blues", "30.0"), (2, "Sharks", "27.5")]),
    ("shots_allowed", [(1, "Blues", "27.0"), (2, "Sharks", "30.2")]),
    ("shot share", [(1, "Blues", "52.6"), (2, "Sharks", "47.7")]),
])
def test_hockey_shots_are_worked_out_from_season_totals(hockey, stat, rows):
    assert _rows(nhl.get_team_rankings(stat=stat)) == rows


def test_a_team_without_games_or_shots_gives_no_ranking(hockey):
    hockey["teams"][0] = _hockey("18", "Sharks", 0, 0, 0)
    for stat in ("shots", "shot_share"):
        assert "could not be read" in nhl.get_team_rankings(stat=stat)["message"]
