"""A team's shot attempts, counted from the NHL's play-by-play."""

import pytest

from sports_skills.nhl import _stats

SHARKS, KRAKEN = 28, 55


def _play(event, team, situation="1551", period="REG"):
    return {"typeDescKey": event, "situationCode": situation, "periodDescriptor": {"periodType": period},
            "details": {"eventOwnerTeamId": team}}


def _game(game_id, home, away, kind=2, state="OFF"):
    ids = {"SJS": SHARKS, "SEA": KRAKEN}
    return {"id": game_id, "gameType": kind, "gameState": state, "gameDate": f"2026-12-{game_id:02d}",
            "homeTeam": {"id": ids[home], "abbrev": home}, "awayTeam": {"id": ids[away], "abbrev": away}}


@pytest.fixture
def asked(monkeypatch):
    urls = []
    games = [_game(1, "SJS", "SEA", kind=1), _game(2, "SJS", "SEA"), _game(3, "SEA", "SJS"),
             _game(4, "SEA", "SJS", state="FUT")]
    plays = [
        _play("shot-on-goal", SHARKS), _play("goal", SHARKS), _play("blocked-shot", SHARKS),
        _play("missed-shot", KRAKEN), _play("shot-on-goal", KRAKEN, "1451"), _play("faceoff", KRAKEN),
        _play("goal", KRAKEN, "0101", "SO"),
    ]

    def fake_request(url, ttl=600):
        urls.append(url)
        return {"games": games} if "club-schedule-season" in url else {"plays": plays}

    monkeypatch.setattr(_stats, "_request", fake_request)
    return urls


def _ask(**params):
    return _stats.get_nhlstats_shot_attempts({"params": params})


def test_attempts_are_counted_by_the_shooters_team(asked):
    out = _ask(team="Sharks")
    assert out["corsi_5v5"] == {"for": 6, "against": 2, "share_pct": 75.0}
    assert out["fenwick_5v5"] == {"for": 4, "against": 2, "share_pct": 66.7}
    assert out["corsi"] == {"for": 6, "against": 4, "share_pct": 60.0}  # a power play counts, a shootout does not


def test_only_finished_games_of_the_season_type_are_counted(asked):
    out = _ask(team="SJS")
    assert (out["games_counted"], out["games_played"]) == (2, 2)
    assert [(g["game_id"], g["home_away"], g["opponent"]) for g in out["games"]] == [
        ("2", "home", "SEA"), ("3", "away", "SEA")]


def test_games_limits_it_to_the_latest_and_says_so(asked):
    out = _ask(team="SJS", games=1)
    assert [g["game_id"] for g in out["games"]] == ["3"]
    assert "last 1 of 2 games" in out["note"]
    assert len(asked) == 2


def test_nothing_to_count_is_said(asked):
    assert "no finished playoffs games" in _ask(team="SJS", season_type="playoffs")["message"]
    assert "team is required" in _ask()["message"]
    assert "Invalid season_type" in _ask(team="SJS", season_type="all")["message"]


def test_a_summary_play_by_play_is_not_counted(monkeypatch):
    # Older games list only goals, shots on goal and penalties, with no skaters on the ice.
    summary = [{key: value for key, value in _play(event, team).items() if key != "situationCode"}
               for event, team in (("shot-on-goal", SHARKS), ("goal", SHARKS), ("shot-on-goal", KRAKEN),
                                   ("penalty", KRAKEN))]

    def fake_request(url, ttl=600):
        return {"games": [_game(2, "SJS", "SEA")]} if "club-schedule-season" in url else {"plays": summary}

    monkeypatch.setattr(_stats, "_request", fake_request)
    out = _ask(team="SJS", season=2008)
    assert out.get("error") is True and "corsi" not in out
    assert "does not record shot attempts" in out["message"] and "game 2" in out["message"]
