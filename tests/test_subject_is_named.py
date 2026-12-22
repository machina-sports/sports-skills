"""A result about one team or player says whose it is.

Asked to compare two teams, an answer gave each the other's points per game: both
lookups held an ESPN id and no name.
"""

import json

import pytest

from sports_skills import _espn_base, cbb, cfb, mlb, nba, nfl, nhl, wnba

LEAGUES = {
    nfl: "football/leagues/nfl",
    nba: "basketball/leagues/nba",
    wnba: "basketball/leagues/wnba",
    nhl: "hockey/leagues/nhl",
    mlb: "baseball/leagues/mlb",
    cfb: "football/leagues/college-football",
    cbb: "basketball/leagues/mens-college-basketball",
}
STATS = {"splits": {"categories": [{"displayName": "Scoring", "stats": [{"name": "points", "value": 30.5}]}]}}


@pytest.fixture
def espn(monkeypatch):
    """Fake ESPN; ``espn.names`` maps the end of a team or athlete URL to its display name."""
    names = {}

    def fetch(url, **kwargs):
        path = url.split("?")[0]
        if path.endswith("/statistics"):
            return json.dumps(STATS).encode(), None
        if path.endswith("/gamelog"):
            return json.dumps({"seasonTypes": [], "events": {}, "names": []}).encode(), None
        for end, name in names.items():
            if path.endswith(end):
                return json.dumps({"id": end.rsplit("/", 1)[1], "displayName": name}).encode(), None
        return None, {"error": True, "status_code": 503, "message": "down"}

    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache_get", lambda key: None)
    monkeypatch.setattr(_espn_base, "_cache_set", lambda *a, **k: None)
    return names


@pytest.mark.parametrize("league", LEAGUES, ids=lambda m: m.__name__.rsplit(".", 1)[1])
def test_stats_and_game_logs_name_their_team_or_player_first(espn, league):
    espn[f"{LEAGUES[league]}/teams/25"] = "San Francisco 49ers"
    espn[f"{LEAGUES[league]}/athletes/77"] = "Brock Purdy"

    for result, subject in (
        (league.get_team_stats(team_id="25"), {"team": {"id": "25", "name": "San Francisco 49ers"}}),
        (league.get_player_stats(player_id="77"), {"player": {"id": "77", "name": "Brock Purdy"}}),
        (league.get_player_game_log(player_id="77"), {"player": {"id": "77", "name": "Brock Purdy"}}),
    ):
        (key, value) = next(iter(subject.items()))
        assert next(iter(result["data"].items())) == (key, value)


def test_a_name_that_cannot_be_read_does_not_fail_the_stats(espn):
    result = nfl.get_team_stats(team_id="25")
    assert result["status"] is True and result["data"]["categories"]
    assert "team" not in result["data"] and result["data"]["team_id"] == "25"


def test_a_depth_chart_names_its_team():
    chart = _espn_base.normalize_depth_chart(
        {"team": {"id": "25", "displayName": "San Francisco 49ers"}, "depthchart": []}
    )
    assert chart["team"] == {"id": "25", "name": "San Francisco 49ers"}
