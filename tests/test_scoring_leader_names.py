"""The basketball scoring leader is the one with the most points per game.

ESPN also ranks the season's points under the bare name "Points". The two lists can
have different leaders, and the bare name read as the answer to "who leads in points".
"""

import json

import pytest

from sports_skills.nba import _connector as nba
from sports_skills.wnba import _connector as wnba


@pytest.mark.parametrize("league", [nba, wnba])
def test_the_season_total_says_it_is_a_total(monkeypatch, league):
    def category(name, player, value):
        return {"displayName": name, "leaders": [{"athlete": {"id": player, "displayName": player}, "value": value}]}

    page = {"categories": [category("Points Per Game", "Doncic", 36.5), category("Points", "Wembanyama", 892.0)]}
    monkeypatch.setattr(league, "_http_fetch", lambda *a, **k: (json.dumps(page).encode(), None))
    monkeypatch.setattr(league, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(league, "_cache_set", lambda *a, **k: None)
    names = {c["name"]: c["leaders"][0]["name"] for c in league.get_leaders({"params": {"season": 2027}})["categories"]}
    assert names == {"Points Per Game": "Doncic", "Total Points": "Wembanyama"}
