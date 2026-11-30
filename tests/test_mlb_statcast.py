"""Tests for the Statcast leaderboard (Baseball Savant grouped search).

No network: `_http_fetch` returns a small CSV in Savant's shape and records the
URL; `_request` (MLB Stats API, for the qualified pool) returns a fixed pool.
"""

import urllib.parse

import pytest

from sports_skills.mlb import _statcast

_CSV = (
    '﻿"pitches","player_id","player_name","velocity","spin_rate","launch_speed","pa","bip","xwoba"\n'
    '337,1,"Miller, Mason",101.5,2500,85.0,90,40,.250\n'
    '1402,2,"Misiorowski, Jacob",99.8,2400,88.1,480,300,.280\n'
    '1052,3,"Burns, Chase",97.7,2350,89.0,420,280,.300\n'
)


@pytest.fixture
def served(monkeypatch):
    calls = {"savant": [], "statsapi": []}

    def fake_fetch(url, headers=None, rate_limiter=None, **kwargs):
        calls["savant"].append((url, headers))
        return _CSV.encode(), None

    def fake_request(path, params=None, ttl=600):
        calls["statsapi"].append((path, params))
        return {"stats": [{"splits": [{"player": {"id": 2}}, {"player": {"id": 3}}]}]}

    monkeypatch.setattr(_statcast, "_http_fetch", fake_fetch)
    monkeypatch.setattr(_statcast, "_request", fake_request)
    monkeypatch.setattr(_statcast, "_cache_get", lambda key: None)
    monkeypatch.setattr(_statcast, "_cache_set", lambda key, value, ttl=300: None)
    return calls


def _query(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def test_fastballs_through_a_date_for_the_qualified_pool(served):
    out = _statcast.get_statcast_leaderboard({"params": {
        "season": 2026, "end_date": "2026-08-01", "pitch_types": "ff, si,FC",
        "qualified": True, "sort_by": "avg_velocity",
    }})
    url, headers = served["savant"][0]
    q = _query(url)
    assert (q["player_type"], q["hfSea"], q["hfGT"], q["hfPT"], q["game_date_lt"], q["group_by"]) == (
        "pitcher", "2026|", "R|", "FF|SI|FC|", "2026-08-01", "name")
    assert "game_date_gt" not in q
    assert "Python-urllib" not in headers["User-Agent"]
    path, params = served["statsapi"][0]
    assert path == "stats"
    assert (params["stats"], params["group"], params["playerPool"], params["startDate"], params["endDate"]) == (
        "byDateRange", "pitching", "qualified", "2026-01-01", "2026-08-01")
    # The reliever with the higher velocity is not qualified.
    assert [(r["player"], r["avg_velocity"]) for r in out["players"]] == [
        ("Jacob Misiorowski", 99.8), ("Chase Burns", 97.7)]
    assert out["qualified_pool"] == 2
    assert out["players"][0]["batted_balls"] == 300


def test_batters_without_dates_use_the_season_pool(served):
    out = _statcast.get_statcast_leaderboard({"params": {
        "player_type": "batter", "season": 2026, "qualified": "true", "game_type": "postseason",
        "sort_by": "avg_exit_velocity", "limit": 1,
    }})
    q = _query(served["savant"][0][0])
    assert (q["player_type"], q["hfGT"]) == ("batter", "F|D|L|W|")
    assert "hfPT" not in q
    params = served["statsapi"][0][1]
    assert (params["stats"], params["group"]) == ("season", "hitting")
    assert [r["player"] for r in out["players"]] == ["Chase Burns"]


def test_min_pitches_and_default_order(served):
    out = _statcast.get_statcast_leaderboard({"params": {"season": 2026, "min_pitches": 1000}})
    assert served["statsapi"] == []
    assert [r["player"] for r in out["players"]] == ["Jacob Misiorowski", "Chase Burns"]
    assert out["total_rows"] == 2


@pytest.mark.parametrize(("params", "message"), [
    ({"player_type": "catcher"}, "Invalid player_type"),
    ({"pitch_types": "FF,XX"}, "Unknown pitch type"),
    ({"end_date": "Aug 1"}, "Invalid end_date"),
    ({"game_type": "spring"}, "Invalid game_type"),
    ({"min_pitches": "many"}, "min_pitches must be a number"),
])
def test_refused_before_any_request(served, params, message):
    out = _statcast.get_statcast_leaderboard({"params": params})
    assert out["error"] is True and message in out["message"]
    assert served["savant"] == [] and served["statsapi"] == []


def test_a_page_that_is_not_the_table_is_an_error(monkeypatch):
    monkeypatch.setattr(_statcast, "_http_fetch", lambda url, **kw: (b"<html>error code: 1010</html>", None))
    monkeypatch.setattr(_statcast, "_cache_get", lambda key: None)
    out = _statcast.get_statcast_leaderboard({"params": {"season": 2026}})
    assert out["error"] is True and "Statcast table" in out["message"]
