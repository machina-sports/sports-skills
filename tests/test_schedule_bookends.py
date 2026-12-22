"""Team schedules name the latest finished game and the next one.

A schedule lists games oldest first, so reading "the last game" off the top of
the list gave the season opener. ``last_game`` / ``next_game`` name the right
rows.
"""

import importlib

import pytest

from sports_skills import _espn_base
from sports_skills._espn_base import schedule_bookends


def _row(event_id, start, status):
    return {"id": event_id, "start_time": start, "status": status}


def test_last_is_latest_finished_and_next_is_earliest_unfinished():
    events = [
        _row("opener", "2025-10-16T00:00Z", "closed"),
        _row("mid", "2025-11-20T00:00Z", "closed"),
        _row("latest", "2025-12-08T00:00Z", "closed"),
        _row("ppd", "2025-12-09T00:00Z", "postponed"),
        _row("next", "2025-12-11T00:00Z", "not_started"),
        _row("later", "2025-12-14T00:00Z", "not_started"),
    ]
    result = schedule_bookends(events)
    assert result["last_game"]["id"] == "latest"
    assert result["next_game"]["id"] == "next"


def test_order_of_rows_does_not_matter():
    events = [
        _row("latest", "2025-12-08T00:00Z", "closed"),
        _row("opener", "2025-10-16T00:00Z", "closed"),
    ]
    assert schedule_bookends(events)["last_game"]["id"] == "latest"


def test_live_game_is_next_not_last():
    events = [_row("done", "2025-12-01T00:00Z", "closed"), _row("now", "2025-12-10T00:00Z", "live")]
    result = schedule_bookends(events)
    assert result["last_game"]["id"] == "done"
    assert result["next_game"]["id"] == "now"


def test_empty_and_bad_rows():
    assert schedule_bookends([]) == {"last_game": None, "next_game": None, "days_off": None}
    assert schedule_bookends(None) == {"last_game": None, "next_game": None, "days_off": None}
    assert schedule_bookends(["x", None]) == {"last_game": None, "next_game": None, "days_off": None}


def _espn_event(event_id, date, status_name):
    return {
        "id": event_id,
        "date": date,
        "name": f"game {event_id}",
        "seasonType": {"id": "2"},
        "competitions": [
            {
                "date": date,
                "status": {"type": {"name": status_name}},
                "competitors": [
                    {"homeAway": "home", "team": {"id": "9"}, "score": {"value": 1, "displayValue": "1"}},
                    {"homeAway": "away", "team": {"id": "8"}, "score": {"value": 0, "displayValue": "0"}},
                ],
            }
        ],
    }


_SEASON = [
    _espn_event("opener", "2025-10-16T00:00Z", "STATUS_FINAL"),
    _espn_event("latest", "2025-12-08T00:00Z", "STATUS_FINAL"),
    _espn_event("next", "2025-12-11T00:00Z", "STATUS_SCHEDULED"),
]


@pytest.mark.parametrize("league", ["nba", "wnba", "nfl", "mlb", "nhl", "cfb", "cbb"])
def test_every_espn_league_schedule_carries_bookends(monkeypatch, league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")

    def fake_request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        code = str((params or {}).get("seasontype") or "2")
        events = list(_SEASON) if code == "2" else []
        return {"team": {"id": "9", "displayName": "Team"}, "events": events}

    monkeypatch.setattr(_espn_base, "espn_request", fake_request)
    if hasattr(connector, "espn_request"):
        monkeypatch.setattr(connector, "espn_request", fake_request)

    result = connector.get_team_schedule({"params": {"team_id": "9", "season": 2025}})
    data = result.get("data", result)
    assert data["last_game"]["id"] == "latest", league
    assert data["next_game"]["id"] == "next", league
