"""The games of a whole league in a past season say so, and what season is being played.

"Who led Washington in points in their bowl win?" was answered the day after Washington's bowl with Washington
State's bowl of the year before: the bowls had been asked for with season=2025, and nothing said they were last year's.
"""

import json

import pytest

from sports_skills import _espn_base, cfb, nfl

CASES = [
    pytest.param(cfb, {"season_type": "postseason"}, id="bowls"),
    pytest.param(cfb, {"week": 3}, id="college week"),
    pytest.param(nfl, {"week": 19}, id="nfl playoffs"),
]


@pytest.fixture
def espn(monkeypatch):
    """ESPN in the postseason of 2026; ``espn.down`` fails the read of the season being played."""
    class Espn:
        asked = []
        down = False

    def fetch(url, **_):
        Espn.asked.append(url)
        year = 2025 if "dates=2025" in url else 2024 if "dates=2024" in url else 2026
        if "dates=" not in url and Espn.down:
            return None, {"error": True, "status_code": 503, "message": "down"}
        game = {"id": "1", "date": f"{year}-12-22T17:00Z", "name": "Utah State at Washington State", "competitions": [{"competitors": []}]}
        return json.dumps({"season": {"year": year, "type": 3}, "events": [game]}).encode(), None

    Espn.asked = []
    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache_get", lambda key: None)
    monkeypatch.setattr(_espn_base, "_cache_set", lambda *a, **k: None)
    return Espn


@pytest.mark.parametrize(("league", "params"), CASES)
@pytest.mark.parametrize("season", [2025, 2024])
def test_a_past_season_is_named_as_such(espn, league, params, season):
    data = league.get_schedule(season=season, **params)["data"]
    assert data["count"] == 1
    assert data["season_note"].startswith(f"Only games of the {season} season are here. The season now is 2026.")
    assert "ask again with season=2026" in data["season_note"]
    assert not [url for url in espn.asked if "/teams/" in url]


@pytest.mark.parametrize(("league", "params"), CASES)
def test_the_season_being_played_has_no_note(espn, league, params):
    assert "season_note" not in league.get_schedule(season=2026, **params)["data"]


def test_without_a_season_nothing_more_is_read(espn):
    assert "season_note" not in cfb.get_schedule(season_type="postseason")["data"]
    assert len(espn.asked) == 1


@pytest.mark.parametrize(("league", "params"), CASES)
def test_the_games_come_without_a_note_when_the_season_now_is_not_known(espn, league, params):
    espn.down = True
    data = league.get_schedule(season=2025, **params)["data"]
    assert data["count"] == 1 and "season_note" not in data
