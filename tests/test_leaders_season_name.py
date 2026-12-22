"""Season leaders name their season: 2026 is 2025-26, which a bare year does not say."""

import json

import pytest

from sports_skills.nba import _connector as nba
from sports_skills.nhl import _connector as nhl


@pytest.mark.parametrize("league", [nba, nhl])
def test_leaders_name_the_season_they_are_from(monkeypatch, league):
    monkeypatch.setattr(league, "_cache_get", lambda key: None)
    monkeypatch.setattr(league, "_cache_set", lambda *a, **k: None)
    monkeypatch.setattr(league, "_http_fetch", lambda url, headers=None: (json.dumps({"categories": []}).encode(), None))
    for year, name in ((2026, "2025-26"), (2000, "1999-00")):
        result = league.get_leaders({"params": {"season": year}})
        assert (result["season"], result["season_name"]) == (year, name)
