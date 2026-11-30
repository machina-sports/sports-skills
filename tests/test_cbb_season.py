"""Tests for Division I season leaders and team four factors (ESPN statistics API).

No network: `_http_fetch` serves small payloads in the API's shape and records the URL.
"""

import json
import urllib.parse

import pytest

from sports_skills.cbb import _season

ATHLETES = {
    "requestedSeason": {"year": 2026},
    "categories": [{"name": "general", "names": ["gamesPlayed", "rebounds"]},
                   {"name": "offensive", "names": ["avgPoints", "points", "fieldGoalPct"]}],
    "athletes": [
        {"athlete": {"id": "1", "displayName": "AJ Dybantsa", "teamShortName": "BYU", "position": {"abbreviation": "F"}},
         "categories": [{"totals": ["35", "240"]}, {"totals": ["25.5", "894", "51.0"]}]},
        {"athlete": {"id": "2", "displayName": "Short Stint", "teamShortName": "X"},
         "categories": [{"totals": ["8", "20"]}, {"totals": ["30.0", "240", "60.0"]}]},
    ],
}


def _team(tid, name, abbr, own, opp):
    keys_general = ["gamesPlayed", "defensiveRebounds"]
    keys_off = ["points", "fieldGoalsMade", "fieldGoalsAttempted", "threePointFieldGoalsMade", "freeThrowsAttempted",
                "turnovers", "offensiveRebounds"]
    return {"team": {"id": tid, "displayName": name, "abbreviation": abbr},
            "categories": [{"totals": [str(own[k]) for k in keys_general]}, {"totals": [str(opp[k]) for k in keys_general]},
                           {"totals": [str(own[k]) for k in keys_off]}, {"totals": [str(opp[k]) for k in keys_off]}]}


DUKE = dict(gamesPlayed=10, defensiveRebounds=300, points=800, fieldGoalsMade=300, fieldGoalsAttempted=600,
            threePointFieldGoalsMade=100, freeThrowsAttempted=200, turnovers=100, offensiveRebounds=120)
DUKE_OPP = dict(gamesPlayed=10, defensiveRebounds=250, points=600, fieldGoalsMade=220, fieldGoalsAttempted=560,
                threePointFieldGoalsMade=60, freeThrowsAttempted=150, turnovers=140, offensiveRebounds=90)
DUKES = dict(DUKE, points=700)
TEAMS = {
    "requestedSeason": {"year": 2025},
    "categories": [{"name": "general", "names": ["gamesPlayed", "defensiveRebounds"]}, {"name": "general"},
                   {"name": "offensive", "names": ["points", "fieldGoalsMade", "fieldGoalsAttempted",
                                                   "threePointFieldGoalsMade", "freeThrowsAttempted", "turnovers",
                                                   "offensiveRebounds"]}, {"name": "offensive"}],
    "teams": [_team("150", "Duke Blue Devils", "DUKE", DUKE, DUKE_OPP),
              _team("256", "James Madison Dukes", "JMU", DUKES, DUKE)],
}


@pytest.fixture
def served(monkeypatch):
    calls = []

    def fetch(url, headers=None, rate_limiter=None, **kwargs):
        calls.append(url)
        return json.dumps(ATHLETES if "/byathlete?" in url else TEAMS).encode(), None

    monkeypatch.setattr(_season, "_http_fetch", fetch)
    monkeypatch.setattr(_season, "_cache_get", lambda key: None)
    monkeypatch.setattr(_season, "_cache_set", lambda key, value, ttl=300: None)
    return calls


def _query(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def test_player_leaders_sorted_server_side(served):
    out = _season.get_player_leaders({"params": {"season": 2026, "limit": 5}})
    q = _query(served[0])
    assert (q["group"], q["season"], q["sort"]) == ("50", "2026", "offensive.points:desc")
    assert [(p["player"], p["points"], p["games_played"]) for p in out["players"]] == [
        ("AJ Dybantsa", 894.0, 35.0), ("Short Stint", 240.0, 8.0)]


def test_player_min_games_and_category_of_sort(served):
    out = _season.get_player_leaders({"params": {"sort": "rebounds", "min_games": 20}})
    assert _query(served[0])["sort"] == "general.rebounds:desc"
    assert [p["player"] for p in out["players"]] == ["AJ Dybantsa"]


def test_four_factors_for_and_against(served):
    out = _season.get_team_four_factors({"params": {"season": 2025, "team": "Duke"}})
    assert [t["team"] for t in out["teams"]] == ["Duke Blue Devils"]  # whole words: not "Dukes"
    duke = out["teams"][0]
    assert duke["efg_pct"] == round(100 * (300 + 50) / 600, 4)
    assert duke["opp_efg_pct"] == round(100 * (220 + 30) / 560, 4)
    assert duke["efg_gap"] == round(duke["efg_pct"] - duke["opp_efg_pct"], 4)
    assert duke["orb_pct"] == round(100 * 120 / (120 + 250), 4)
    assert duke["opp_orb_pct"] == round(100 * 90 / (90 + 300), 4)
    assert duke["tov_pct"] == round(100 * 100 / (600 + 0.44 * 200 + 100), 4)
    assert duke["scoring_margin"] == 20.0
    possessions = ((600 - 120 + 100 + 88) + (560 - 90 + 140 + 66)) / 2
    assert duke["off_efficiency"] == round(100 * 800 / possessions, 2)


def test_default_sort_is_net_efficiency(served):
    out = _season.get_team_four_factors({"params": {}})
    assert [t["team"] for t in out["teams"]][0] == "Duke Blue Devils"


@pytest.mark.parametrize(("call", "params", "message"), [
    ("get_player_leaders", {"sort": "dunks"}, "Invalid sort"),
    ("get_player_leaders", {"limit": 500}, "between 1 and 200"),
    ("get_player_leaders", {"season": "2024-25"}, "Invalid season"),
    ("get_team_four_factors", {"season": "last"}, "Invalid season"),
])
def test_refused_before_any_request(served, call, params, message):
    out = getattr(_season, call)({"params": params})
    assert out["error"] is True and message in out["message"]
    assert served == []
