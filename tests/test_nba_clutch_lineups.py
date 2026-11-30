"""Tests for NBA clutch team stats, lineups and the league player dashboard.

No network: `_request` is replaced by a fake that returns small resultSets
payloads in stats.nba.com's shape and records what was asked.
"""

import pytest

from sports_skills.nba import _stats


def _payload(name, headers, rows):
    return {"resultSets": [{"name": name, "headers": headers, "rowSet": rows}]}


@pytest.fixture
def served(monkeypatch):
    calls = []
    tables = {
        "leaguedashteamclutch": _payload("LeagueDashTeamClutch", ["TEAM_ID", "TEAM_NAME", "NET_RATING"],
                                         [[1, "Los Angeles Lakers", 26.0], [2, "Oklahoma City Thunder", 23.8]]),
        "leaguedashlineups": _payload("Lineups", ["GROUP_NAME", "TEAM_ABBREVIATION", "MIN", "POSS", "NET_RATING"], [
            ["A - B - C - D - E", "MIL", 120.0, 205, 30.7],
            ["F - G - H - I - J", "MIN", 709.7, 1450, 4.1],
            ["K - L - M - N - O", "BOS", 80.0, 150, 40.0],
        ]),
        "leaguedashplayerstats": _payload("LeagueDashPlayerStats", ["PLAYER_NAME", "TEAM_ABBREVIATION", "GP", "MIN", "USG_PCT"], [
            ["Luka Doncic", "LAL", 64, 2289.0, 0.368],
            ["Giannis Antetokounmpo", "MIL", 36, 1039.0, 0.358],
            ["Jaylen Brown", "BOS", 71, 2442.0, 0.351],
        ]),
    }

    def fake_request(endpoint, params, ttl=600):
        calls.append((endpoint, params))
        return tables[endpoint]

    monkeypatch.setattr(_stats, "_request", fake_request)
    return calls


class TestClutch:
    def test_clutch_uses_the_nba_definition(self, served):
        out = _stats.get_nbastats_team_clutch({"params": {"season": 2025, "measure": "advanced",
                                                          "sort_by": "net_rating", "limit": 1}})
        endpoint, params = served[0]
        assert endpoint == "leaguedashteamclutch"
        assert (params["ClutchTime"], params["AheadBehind"], params["PointDiff"]) == ("Last 5 Minutes", "Ahead or Behind", 5)
        assert out["teams"][0]["team_name"] == "Los Angeles Lakers"
        assert "within 5" in out["clutch"]

    def test_a_clutch_parameter_does_not_reach_team_stats(self, monkeypatch):
        seen = []
        monkeypatch.setattr(_stats, "_request", lambda endpoint, params, ttl=600: seen.append(endpoint) or
                            _payload("LeagueDashTeamStats", ["TEAM_ID", "TEAM_NAME"], [[1, "Boston Celtics"]]))
        _stats.get_nbastats_team_stats({"params": {"season": 2025, "_clutch": "yes", "clutch": True}})
        assert seen == ["leaguedashteamstats"]

    def test_without_clutch_the_regular_table_is_used(self, monkeypatch):
        seen = []
        monkeypatch.setattr(_stats, "_request", lambda endpoint, params, ttl=600: seen.append(endpoint) or
                            _payload("LeagueDashTeamStats", ["TEAM_ID", "TEAM_NAME"], [[1, "Boston Celtics"]]))
        out = _stats.get_nbastats_team_stats({"params": {"season": 2025}})
        assert seen == ["leaguedashteamstats"]
        assert "clutch" not in out


class TestLineups:
    def test_five_man_by_default_with_possession_floor(self, served):
        out = _stats.get_nbastats_lineups({"params": {"season": 2025, "measure": "advanced", "min_possessions": 200,
                                                      "sort_by": "net_rating", "limit": 1}})
        endpoint, params = served[0]
        assert endpoint == "leaguedashlineups" and params["GroupQuantity"] == 5
        assert out["lineups"][0]["group_name"] == "A - B - C - D - E"
        assert out["matching"] == 2

    def test_most_minutes_and_team_filter(self, served):
        top = _stats.get_nbastats_lineups({"params": {"sort_by": "min", "limit": 1}})
        assert top["lineups"][0]["team_abbreviation"] == "MIN"
        boston = _stats.get_nbastats_lineups({"params": {"team": "BOS"}})
        assert [r["group_name"] for r in boston["lineups"]] == ["K - L - M - N - O"]

    @pytest.mark.parametrize(("params", "message"), [
        ({"group_size": 6}, "group_size must be"),
        ({"min_minutes": -1}, "min_minutes must not be negative"),
        ({"min_possessions": "lots"}, "min_possessions must be a number"),
    ])
    def test_refused_before_any_request(self, served, params, message):
        out = _stats.get_nbastats_lineups({"params": params})
        assert out["error"] is True and message in out["message"]
        assert served == []

    def test_possession_floor_needs_the_advanced_table(self, monkeypatch):
        monkeypatch.setattr(_stats, "_request", lambda endpoint, params, ttl=600:
                            _payload("Lineups", ["GROUP_NAME", "TEAM_ABBREVIATION", "MIN"], [["A - B", "MIL", 10.0]]))
        out = _stats.get_nbastats_lineups({"params": {"min_possessions": 100}})
        assert out["error"] is True and "advanced" in out["message"]


class TestPlayerDashboard:
    def test_usage_table_minutes_per_game_come_from_totals(self, served):
        out = _stats.get_nbastats_player_dashboard({"params": {"season": 2025, "measure": "usage",
                                                               "min_minutes_per_game": 30, "sort_by": "usg_pct"}})
        endpoint, params = served[0]
        assert endpoint == "leaguedashplayerstats" and params["MeasureType"] == "Usage"
        names = [r["player_name"] for r in out["players"]]
        assert names == ["Luka Doncic", "Jaylen Brown"]
        assert out["players"][0]["min_per_game"] == 35.8

    def test_min_games(self, served):
        out = _stats.get_nbastats_player_dashboard({"params": {"measure": "usage", "min_games": 65}})
        assert [r["player_name"] for r in out["players"]] == ["Jaylen Brown"]
