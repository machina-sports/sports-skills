"""Bowls and the College Football Playoff: how to ask for them, and which game is which."""

import pytest

from sports_skills import cfb
from sports_skills.cfb import _connector


def _event(headline=None):
    notes = [{"type": "event", "headline": headline}] if headline else []
    return {
        "id": "1",
        "name": "Miami vs Utah",
        "date": "2026-12-31T00:30Z",
        "season": {"year": 2026, "type": 3},
        "competitions": [{"date": "2026-12-31T00:30Z", "notes": notes, "competitors": []}],
    }


def _espn(monkeypatch, events):
    asked = []

    def request(path, resource, params=None):
        asked.append(params)
        return {"events": events, "season": {"year": 2026, "type": 3}, "week": {"number": 1}}

    monkeypatch.setattr(_connector, "espn_request", request)
    return asked


@pytest.mark.parametrize(
    ("args", "params"),
    [
        ({"season_type": "playoff"}, {"seasontype": 3, "week": 999}),
        ({"season_type": "postseason"}, {"seasontype": 3, "week": 1}),
        ({"season_type": "playoff", "season": 2025}, {"dates": "2025", "seasontype": 3, "week": 999}),
        ({"season": 2026, "week": 3}, {"dates": "2026", "seasontype": 2, "week": 3}),
    ],
)
def test_the_schedule_reads_the_bowls_and_the_playoff(monkeypatch, args, params):
    asked = _espn(monkeypatch, [_event()])
    assert cfb.get_schedule(**args)["status"] is True
    assert asked == [params]


def test_a_postseason_game_names_its_bowl_and_round(monkeypatch):
    headline = "College Football Playoff Quarterfinal at the Vrbo Fiesta Bowl"
    _espn(monkeypatch, [_event(headline), _event()])
    games = cfb.get_schedule(season_type="playoff")["data"]["events"]
    assert [game["event_note"] for game in games] == [headline, ""]


def test_a_week_without_games_says_where_the_postseason_is(monkeypatch):
    """Week 19 is not a week ESPN has; its empty reply read as "no playoff games are listed"."""
    _espn(monkeypatch, [])
    result = cfb.get_schedule(season=2026, week=19)
    assert result["status"] is False
    assert "season_type='playoff'" in result["message"] and "season_type='postseason'" in result["message"]


def test_an_unknown_season_type_is_refused(monkeypatch):
    asked = _espn(monkeypatch, [])
    result = cfb.get_schedule(season_type="finals")
    assert result["status"] is False and "playoff" in result["message"]
    assert asked == []
