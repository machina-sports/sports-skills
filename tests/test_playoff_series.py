"""A team's schedule says how many games each side won in a playoff series.

ESPN names every playoff game ("NBA Finals - Game 5") but the name was dropped, so a
4-1 Finals was counted from a list of games and came out as 4-2.
"""

import pytest

from sports_skills import _espn_base, mlb, nba, nhl, wnba

SPURS, KNICKS, CAVS = ("24", "San Antonio Spurs"), ("18", "New York Knicks"), ("5", "Cleveland Cavaliers")


def _game(number, date, note, home, away, home_score, away_score, status="STATUS_FINAL"):
    sides = [("home", home, home_score, away_score), ("away", away, away_score, home_score)]
    final = status == "STATUS_FINAL"
    return {
        "id": str(number),
        "date": date,
        "name": f"{away[1]} at {home[1]}",
        "seasonType": {"id": "3"},
        "competitions": [
            {
                "date": date,
                "notes": [{"type": "event", "headline": note}] if note else [],
                "status": {"type": {"name": status, "completed": final, "state": "post" if final else "pre"}},
                "competitors": [
                    {
                        "homeAway": side,
                        "team": {"id": team[0], "displayName": team[1]},
                        **({"score": {"displayValue": str(own), "value": own}, "winner": own > other} if final else {}),
                    }
                    for side, team, own, other in sides
                ],
            }
        ],
    }


FINALS = [
    _game(4, "2026-06-04T00:30Z", "NBA Finals - Game 1", SPURS, KNICKS, 95, 105),
    _game(5, "2026-06-06T00:30Z", "NBA Finals - Game 2", SPURS, KNICKS, 104, 105),
    _game(6, "2026-06-09T00:30Z", "NBA Finals - Game 3", KNICKS, SPURS, 111, 115),
    _game(7, "2026-06-11T00:30Z", "NBA Finals - Game 4", KNICKS, SPURS, 107, 106),
    _game(8, "2026-06-14T00:30Z", "NBA Finals - Game 5", SPURS, KNICKS, 90, 94),
]
EAST = [_game(3, "2026-05-26T00:00Z", "East Finals - Game 1", CAVS, KNICKS, 93, 130)]


def _schedule(monkeypatch, games, module=nba):
    page = {"team": {"id": "18", "displayName": "New York Knicks"}, "events": games}
    asked = []
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: asked.append(a) or page)
    result = module.get_team_schedule(team_id="18", season=2026, season_type="postseason")
    assert result["status"] is True, result
    assert asked[-1][2] == {"season": 2026, "seasontype": "3"}
    return result["data"]


@pytest.mark.parametrize("module", [nba, nhl, mlb, wnba])
def test_says_how_many_games_each_side_won_in_a_series(monkeypatch, module):
    data = _schedule(monkeypatch, EAST + FINALS, module)
    assert data["playoff_series"] == [
        {"round": "East Finals", "games_won": {"New York Knicks": 1, "Cleveland Cavaliers": 0}},
        {"round": "NBA Finals", "games_won": {"New York Knicks": 4, "San Antonio Spurs": 1}},
    ]
    assert data["events"][-1]["event_note"] == "NBA Finals - Game 5"


def test_counts_only_the_games_already_played(monkeypatch):
    nxt = _game(6, "2026-06-09T00:30Z", "NBA Finals - Game 3", KNICKS, SPURS, 0, 0, "STATUS_SCHEDULED")
    (series,) = _schedule(monkeypatch, [*FINALS[:2], nxt])["playoff_series"]
    assert series["games_won"] == {"New York Knicks": 2, "San Antonio Spurs": 0}


def test_leaves_out_a_series_with_a_game_missing(monkeypatch):
    assert "playoff_series" not in _schedule(monkeypatch, FINALS[:2] + FINALS[3:])


def test_a_schedule_without_a_series_is_unchanged(monkeypatch):
    data = _schedule(monkeypatch, [_game(1, "2025-11-01T00:00Z", None, SPURS, KNICKS, 95, 105)])
    assert "playoff_series" not in data
    assert "event_note" not in data["events"][0]
