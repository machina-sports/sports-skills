"""Tests for WNBA league dashboards (NBA Stats API, LeagueID 10).

No network: `_request` is replaced by a fake that serves small resultSets
payloads and records the parameters it was asked for.
"""

import pytest

from sports_skills.wnba import _stats


def _payload(name, headers, rows):
    return {"resultSets": [{"name": name, "headers": headers, "rowSet": rows}]}


PLAYERS = _payload("LeagueDashPlayerStats", ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GP", "PTS", "REB",
                                             "FGA", "FTA", "DD2"], [
    [1, "A'ja Wilson", "LVA", 27, 26.8, 10.1, 19.0, 8.0, 15],
    [2, "Kelsey Mitchell", "IND", 29, 23.6, 2.5, 16.0, 5.0, 0],
    [3, "Bench Player", "LVA", 6, 30.0, 1.0, 20.0, 0.0, 0],
])
TEAMS = _payload("LeagueDashTeamStats", ["TEAM_ID", "TEAM_NAME", "GP", "W", "L", "PTS", "PLUS_MINUS"], [
    [10, "Washington Mystics", 29, 16, 13, 2349, -53],
    [11, "Minnesota Lynx", 30, 24, 6, 2550, 270],
])


@pytest.fixture
def served(monkeypatch):
    calls = []

    def fake_request(endpoint, params, ttl=600):
        calls.append((endpoint, params))
        return PLAYERS if endpoint == "leaguedashplayerstats" else TEAMS

    monkeypatch.setattr(_stats, "_request", fake_request)
    return calls


def test_player_window_location_and_league(served):
    out = _stats.get_wnbastats_player_stats({"params": {"season": 2026, "end_date": "2026-08-01",
                                                        "location": "road", "min_games": 15}})
    endpoint, params = served[0]
    assert endpoint == "leaguedashplayerstats"
    assert (params["LeagueID"], params["Season"], params["DateTo"], params["DateFrom"], params["Location"],
            params["PerMode"]) == ("10", "2026", "08/01/2026", "", "Road", "PerGame")
    assert [p["player_name"] for p in out["players"]] == ["A'ja Wilson", "Kelsey Mitchell"]  # sorted by pts
    assert out["players"][0]["ts_pct"] == round(26.8 / (2 * (19.0 + 0.44 * 8.0)), 4)


def test_team_filter_and_sort(served):
    out = _stats.get_wnbastats_player_stats({"params": {"team": "LVA", "sort_by": "dd2"}})
    assert [p["player_name"] for p in out["players"]] == ["A'ja Wilson", "Bench Player"]


def test_team_totals_with_pythagorean_wins(served):
    out = _stats.get_wnbastats_team_stats({"params": {"season": 2026, "sort_by": "wins_above_pythagorean"}})
    params = served[0][1]
    assert (params["PerMode"], params["MeasureType"]) == ("Totals", "Base")
    top = out["teams"][0]
    expected = 29 * 2349**13.91 / (2349**13.91 + 2402**13.91)
    assert top["team_name"] == "Washington Mystics"
    assert top["pythagorean_wins"] == round(expected, 2) and top["wins_above_pythagorean"] == round(16 - expected, 2)


def test_no_pythagorean_from_rounded_per_game_points(served):
    out = _stats.get_wnbastats_team_stats({"params": {"per_mode": "per_game"}})
    assert "pythagorean_wins" not in out["teams"][0]


@pytest.mark.parametrize(("params", "message"), [
    ({"season": "2026-27"}, "Invalid season"),
    ({"location": "neutral"}, "Invalid location"),
    ({"end_date": "Aug 1"}, "Invalid end_date"),
    ({"measure": "usage"}, "Invalid measure"),
    ({"per_mode": "per_36"}, "Invalid per_mode"),
    ({"last_n_games": 10, "end_date": "2026-08-01"}, "cannot be combined"),
    ({"min_games": -1}, "must not be negative"),
])
def test_refused_before_any_request(served, params, message):
    out = _stats.get_wnbastats_player_stats({"params": params})
    assert out["error"] is True and message in out["message"]
    assert served == []
