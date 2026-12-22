"""get_hot_players: who is scoring most over the last 7, 15 or 30 days, next to their season."""

import json

import pytest

from sports_skills import nba
from sports_skills.cli import _REGISTRY
from sports_skills.nba import _form

TEAMS = {"teams": [{"id": "13", "name": "Los Angeles Lakers"}, {"id": "30", "name": "Charlotte Hornets"}]}


def _split(split, season, games, points, rebounds=5.0, assists=4.0, threes=2.0, source=0):
    return {
        "seasonId": season,
        "statSourceId": source,
        "statSplitTypeId": split,
        "stats": {"42": games},
        "averageStats": {"0": points, "6": rebounds, "3": assists, "17": threes},
    }


def _player(name, team, season_points, week, games=3, status="ACTIVE", extra=(), rostered=99.0):
    stats = [_split(0, 2027, 28.0, season_points), *extra]
    if week is not None:
        stats.append(_split(1, 2027, float(games), week, rebounds=6.04, assists=10.666666666666666, threes=4.333333333))
    return {
        "player": {
            "id": 1,
            "fullName": name,
            "proTeamId": team,
            "injuryStatus": status,
            "stats": stats,
            "ownership": {"percentOwned": rostered},
        }
    }


@pytest.fixture
def served(monkeypatch):
    calls = []

    def serve(*players, error=None):
        def fetch(url, headers=None, **_):
            calls.append((url, json.loads(headers["x-fantasy-filter"])))
            return (None, error) if error else (json.dumps({"players": list(players)}).encode(), None)

        monkeypatch.setattr(_form, "_http_fetch", fetch)
        monkeypatch.setattr(_form, "_end_year_season", lambda: 2027)
        monkeypatch.setattr(_form, "get_teams", lambda: TEAMS)
        monkeypatch.setattr(_form, "_cache_get", lambda _key: None)
        return calls

    return serve


def test_the_week_ranks_the_players_and_the_season_stands_beside_it(served):
    calls = served(
        _player("LaMelo Ball", 30, 19.434782608695652, 29.666666666666668),
        _player("Luka Doncic", 13, 36.5, 41.0),
        _player("Hurt Star", 13, 31.0, 33.0, status="OUT"),
    )
    out = nba.get_hot_players()["data"]
    assert [(row["name"], row["points"]) for row in out["players"]] == [
        ("Luka Doncic", 41.0),
        ("Hurt Star", 33.0),
        ("LaMelo Ball", 29.7),
    ]
    assert out["players"][2] == {
        "name": "LaMelo Ball",
        "team": "Charlotte Hornets",
        "games": 3,
        "points": 29.7,
        "rebounds": 6.0,
        "assists": 10.7,
        "threes": 4.3,
        "points_season": 19.4,
        "points_change": 10.3,  # 29.7 - 19.4: the difference of the two numbers shown
        "rostered_percent": 99,
    }
    assert out["players"][1]["injury_status"] == "out"
    assert out["days"] == 7 and out["season"] == "2026-27"
    # The biggest rise is its own list: the season's leaders are on top of every other one.
    assert [row["name"] for row in out["biggest_rises"]] == ["LaMelo Ball", "Luka Doncic", "Hurt Star"]
    url, wanted = calls[0]
    assert "/fba/seasons/2027/" in url
    assert wanted["players"]["filterStatsForTopScoringPeriodIds"]["additionalValue"] == ["002027", "012027"]


def test_one_game_is_no_streak_and_projections_are_no_games(served):
    projected = _split(1, 2027, 4.0, 60.0, source=1)
    last_year = _split(1, 2026, 4.0, 55.0)
    served(
        _player("One Night", 13, 10.0, 45.0, games=1),
        _player("No Games", 13, 10.0, None, extra=(projected, last_year)),
        _player("Steady", 30, 20.0, 22.0),
    )
    assert [row["name"] for row in nba.get_hot_players()["data"]["players"]] == ["Steady"]


def test_a_longer_window_another_number_and_a_limit(served):
    fortnight = [_split(2, 2027, 7.0, 30.0, rebounds=14.0), _split(2, 2027, 6.0, 20.0, rebounds=9.0)]
    calls = served(
        _player("Board Man", 13, 25.0, 30.0, extra=fortnight[:1]),
        _player("Small Guard", 30, 25.0, 40.0, extra=fortnight[1:]),
    )
    out = nba.get_hot_players(days=15, stat="rebounds", limit=1)["data"]
    assert [(row["name"], row["rebounds"], row["rebounds_season"]) for row in out["players"]] == [("Board Man", 14.0, 5.0)]
    assert calls[0][1]["players"]["filterStatsForTopScoringPeriodIds"]["additionalValue"] == ["002027", "022027"]


def test_a_waiver_pickup_is_hot_and_still_free_in_most_leagues(served):
    served(
        _player("Everyone's Star", 13, 30.0, 40.0, rostered=99.9),
        _player("Free Agent", 30, 9.0, 21.0, rostered=31.4),
        _player("Hurt Free Agent", 30, 9.0, 25.0, rostered=20.0, status="OUT"),
    )
    out = nba.get_hot_players(max_rostered=50)["data"]
    assert [(row["name"], row["rostered_percent"]) for row in out["players"]] == [
        ("Hurt Free Agent", 20),
        ("Free Agent", 31),
    ]
    assert [row["name"] for row in out["biggest_rises"]] == ["Hurt Free Agent", "Free Agent"]


@pytest.mark.parametrize(("params", "message"), [({"days": 5}, "7, 15 or 30"), ({"stat": "dunks"}, "points, rebounds")])
def test_an_unknown_window_or_number_is_refused_before_any_request(served, params, message):
    calls = served()
    out = nba.get_hot_players(**params)
    assert out["status"] is False and message in out["message"]
    assert calls == []


def test_no_games_and_no_answer_are_different(served):
    served(_player("Resting", 13, 25.0, None))
    out = nba.get_hot_players()
    assert out["status"] is True and out["data"]["players"] == []
    assert out["message"] == "No NBA player has two games in the last 7 days."
    served(error={"error": True, "message": "HTTP 503"})
    assert nba.get_hot_players()["status"] is False


def test_the_command_line_offers_it():
    assert _REGISTRY["nba"]["get_hot_players"] == {"optional": ["days", "stat", "limit", "max_rostered"]}
