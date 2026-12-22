"""get_game_part: one quarter or the last minutes of a game, with a player's numbers in it."""

import time

import pytest

from sports_skills import _game_part, cbb, cfb, nba, nfl, wnba
from sports_skills.cli import _REGISTRY

NOW = int(time.time())
TOWNS, HART, HARDEN, MOBLEY = "1", "2", "3", "4"


def play(period, clock, text, kind, who=(), *, score=None, attempt=0, points=0, team="18"):
    """One ESPN play; ``attempt`` is the points tried, ``points`` the points made, ``score`` is (home, away)."""
    return {
        "text": text,
        "type": {"text": kind},
        "period": {"number": period},
        "clock": {"displayValue": clock},
        "homeScore": score[0],
        "awayScore": score[1],
        "shootingPlay": bool(attempt),
        "scoringPlay": bool(points),
        "scoreValue": points,
        "pointsAttempted": attempt,
        "team": {"id": team},
        "participants": [{"athlete": {"id": i}} for i in who],
    }


PLAYS = [
    play(1, "12:00", "Jumpball", "Jumpball", score=(0, 0)),
    play(1, "5:00", "Towns makes 25-foot three point jumper (Hart assists)", "Jump Shot", (TOWNS, HART), score=(0, 3), attempt=3, points=3),
    play(1, "0.0", "End of the 1st Quarter", "End Period", score=(0, 3)),
    play(4, "11:40", "Towns makes layup", "Layup Shot", (TOWNS,), score=(90, 85), attempt=2, points=2),
    play(4, "9:00", "Harden enters the game for Mobley", "Substitution", (HARDEN, MOBLEY), score=(90, 85), team="5"),
    play(4, "2:01", "Harden makes free throw 1 of 1", "Free Throw - 1 of 1", (HARDEN,), score=(91, 85), attempt=1, points=1, team="5"),
    play(4, "2:00", "Mobley blocks Towns 's layup", "Layup Shot", (TOWNS, MOBLEY), score=(91, 85), attempt=2),
    play(4, "31.0", "Towns lost ball turnover (Harden steals)", "Lost Ball\nTurnover", (TOWNS, HARDEN), score=(91, 85)),
    play(4, "6.4", "Towns makes dunk", "Dunk Shot", (TOWNS,), score=(91, 87), attempt=2, points=2),
    play(4, "0.5", "Towns misses heave jump shot", "Heave Jump Shot", (TOWNS,), score=(91, 87), attempt=3),
    play(4, "0.0", "Towns offensive rebound", "Offensive Rebound", (TOWNS,), score=(91, 87)),
    play(4, "0.0", "End of Game", "End Game", score=(91, 87)),
]
NAMES = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK"]


def row(player_id, name, stats, **more):
    return {"athlete": {"id": player_id, "displayName": name}, "stats": stats, **more}


@pytest.fixture
def game(monkeypatch):
    """One finished Knicks game at Cleveland; the test may change any part of it."""
    summary = {
        "header": {
            "id": "77",
            "competitions": [
                {
                    "status": {"type": {"state": "post", "name": "STATUS_FINAL", "detail": "Final"}},
                    "competitors": [
                        {"id": "5", "homeAway": "home", "score": "91", "team": {"id": "5", "abbreviation": "CLE", "displayName": "Cleveland Cavaliers"}},
                        {"id": "18", "homeAway": "away", "score": "87", "team": {"id": "18", "abbreviation": "NY", "displayName": "New York Knicks"}},
                    ],
                }
            ],
        },
        "plays": [dict(p) for p in PLAYS],
        "boxscore": {
            "players": [
                {
                    "team": {"abbreviation": "NY"},
                    "statistics": [
                        {
                            "names": NAMES,
                            "athletes": [
                                # Two turnovers in the box score, one in the plays: ESPN's plays miss some.
                                row(TOWNS, "Karl-Anthony Towns", ["38", "7", "3-4", "1-1", "0-0", "1", "0", "2", "0", "0"]),
                                row(HART, "Josh Hart", ["30", "0", "0-0", "0-0", "0-0", "0", "1", "0", "0", "0"]),
                                row("9", "Andre Drummond", [], didNotPlay=True, reason="COACH'S DECISION"),
                            ],
                        }
                    ],
                },
                {
                    "team": {"abbreviation": "CLE"},
                    "statistics": [
                        {
                            "names": NAMES,
                            "athletes": [
                                row(HARDEN, "James Harden", ["35", "1", "0-0", "0-0", "1-1", "0", "0", "0", "1", "0"]),
                                row(MOBLEY, "Evan Mobley", ["33", "0", "0-0", "0-0", "0-0", "0", "0", "0", "0", "1"]),
                            ],
                        }
                    ],
                },
            ]
        },
    }
    events = [
        {"id": "70", "status": "closed", "start_ts": NOW - 300_000},
        {"id": "77", "status": "closed", "start_ts": NOW - 80_000},
        {"id": "78", "status": "postponed", "start_ts": NOW - 4_000},
        {"id": "80", "status": "not_started", "start_ts": NOW + 80_000},
    ]
    schedule = lambda request: {"team": {"id": "18"}, "events": events}  # noqa: E731
    monkeypatch.setattr(nba, "_get_team_schedule", schedule)
    monkeypatch.setattr(_game_part, "espn_summary", lambda path, event_id: summary if event_id == "77" else None)
    return summary


def test_a_players_quarter_comes_from_the_teams_latest_game(game):
    data = nba.get_game_part(team_id="Knicks", period=4, player="Towns")["data"]
    assert data["game"] == {
        "event_id": "77",
        "status": "Final",
        "home": {"team": "Cleveland Cavaliers", "score": 91},
        "away": {"team": "New York Knicks", "score": 87},
    }
    assert data["part"] == "4th quarter"
    # A missed heave is not an attempt, in the plays as in the box score.
    assert data["player"] == {
        "name": "Karl-Anthony Towns",
        "team": "NY",
        "played": True,
        "in_this_part": {"PTS": 4, "FG": "2-3", "3PT": "0-0", "FT": "0-0", "REB": 1, "AST": 0, "STL": 0, "BLK": 0},
        "not_counted": ["TO"],
    }
    assert [p["text"] for p in data["plays"]] == [p["text"] for p in PLAYS[3:11] if "Towns" in p["text"]]


def test_the_last_minutes_are_counted_back_from_the_end(game):
    data = nba.get_game_part(event_id="77", last_minutes=2)["data"]
    assert data["part"] == "last 2 minutes"
    assert data["score_before"] == {"CLE": 91, "NY": 85} and data["score_after"] == {"CLE": 91, "NY": 87}
    assert [p["clock"] for p in data["plays"]] == ["2:00", "31.0", "6.4", "0.5", "0.0"]
    assert data["plays"][2] == {"period": 4, "clock": "6.4", "team": "NY", "text": "Towns makes dunk", "score": "CLE 91, NY 87"}
    assert data["top_scorers"] == [{"player": "Karl-Anthony Towns", "team": "NY", "points": 2}]


def test_the_last_minutes_of_one_period(game):
    data = nba.get_game_part(event_id="77", period=1, last_minutes=5)["data"]
    assert data["part"] == "last 5 minutes of the 1st quarter"
    assert [p["clock"] for p in data["plays"]] == ["5:00"]
    assert data["score_before"] == {"CLE": 0, "NY": 0} and data["score_after"] == {"CLE": 0, "NY": 3}


def test_a_long_part_gives_its_scoring_plays_only(game):
    game["plays"][8:8] = [play(4, "20.0", f"Miss {i}", "Jump Shot", (HART,), score=(91, 85), attempt=2) for i in range(80)]
    data = nba.get_game_part(event_id="77", period=4)["data"]
    assert data["plays_shown"] == "scoring plays only"
    assert [p["text"] for p in data["plays"]] == ["Towns makes layup", "Harden makes free throw 1 of 1", "Towns makes dunk"]
    assert "plays_shown" not in nba.get_game_part(event_id="77", period=1)["data"]


def test_the_last_minutes_of_a_live_game_end_now(game):
    game["header"]["competitions"][0]["status"]["type"] = {"state": "in", "name": "STATUS_IN_PROGRESS", "detail": "1:59 - 4th Quarter"}
    game["plays"] = game["plays"][:7]
    data = nba.get_game_part(event_id="77", last_minutes=2)["data"]
    assert data["game"]["status"] == "1:59 - 4th Quarter"
    assert [p["clock"] for p in data["plays"]] == ["2:01", "2:00"]


def test_a_player_who_sat_out_is_said_to_have_not_played(game):
    data = nba.get_game_part(team_id="Knicks", period=4, player="Andre Drummond")["data"]
    assert data["player"] == {"name": "Andre Drummond", "team": "NY", "played": False, "note": "Did not play: COACH'S DECISION."}


def test_a_name_missing_from_the_box_score_is_not_called_a_player_who_sat_out(game):
    """It may be a player who was out, or a name spelled another way."""
    data = nba.get_game_part(team_id="Knicks", period=4, player="Brunson")["data"]
    assert data["player"] == {
        "name": "Brunson",
        "note": "Nobody by this name is in the game's box score. A player who was out is not listed in it.",
    }
    assert data["plays"] == [] and data["top_scorers"][0] == {"player": "Karl-Anthony Towns", "team": "NY", "points": 4}


def test_a_team_between_seasons_has_no_game_to_read(game, monkeypatch):
    monkeypatch.setattr(nba, "_get_team_schedule", lambda request: {"team": {"id": "18"}, "events": []})
    result = nba.get_game_part(team_id="Knicks", period=4)
    assert result["status"] is False and "Give event_id" in result["message"]


def test_a_name_two_players_share_is_asked_back(game):
    game["boxscore"]["players"][1]["statistics"][0]["athletes"].append(row("8", "Anthony Towns", ["1"] + ["0"] * 9))
    result = nba.get_game_part(event_id="77", period=4, player="Towns")
    assert result["status"] is False and "Karl-Anthony Towns, Anthony Towns" in result["message"]


@pytest.mark.parametrize(
    "params, message",
    [
        ({"team_id": "Knicks"}, "period"),
        ({"period": 4}, "team_id"),
        ({"team_id": "Knicks", "period": 5}, "has no 1st overtime"),
        ({"team_id": "Knicks", "last_minutes": 0}, "last_minutes"),
        ({"team_id": "Knicks", "period": "x"}, "period"),
        ({"event_id": "404", "period": 1}, "No data"),
    ],
)
def test_what_cannot_be_read_is_said(game, params, message):
    result = nba.get_game_part(**params)
    assert result["status"] is False and message in result["message"]


def test_blank_options_count_as_left_out(game):
    """Callers that fill in every option send blanks for the ones they do not use."""
    data = nba.get_game_part(team_id="Knicks", event_id="", period="4", last_minutes="", player="")["data"]
    assert data["part"] == "4th quarter" and "player" not in data
    assert nba.get_game_part(team_id="", event_id="77", period=0, last_minutes="2")["data"]["part"] == "last 2 minutes"


def test_a_game_that_has_not_started_is_said(game):
    game["header"]["competitions"][0]["status"]["type"] = {"state": "pre", "name": "STATUS_SCHEDULED", "detail": "Wed"}
    result = nba.get_game_part(event_id="77", period=1)
    assert result["status"] is False and "not started" in result["message"]


def test_football_gives_the_plays_of_its_drives(game, monkeypatch):
    def snap(i, clock, text, score, kind="Rush"):
        return {"id": str(i), "text": text, "type": {"text": kind}, "period": {"number": 4}, "clock": {"displayValue": clock}, "homeScore": score[0], "awayScore": score[1], "scoringPlay": False}

    game["drives"] = {
        "previous": [
            {"id": "1", "team": {"abbreviation": "NY"}, "plays": [snap(1, "3:10", "Run for 4 yards", (20, 20)), snap(2, "1:58", "Field goal is good", (20, 23), "Field Goal Good")]},
            {"id": "2", "team": {"abbreviation": "CLE"}, "plays": [snap(3, "0:05", "Field goal is no good", (20, 23)), snap(4, "0:00", "END GAME", (20, 23), "End of Game")]},
        ]
    }
    data = nfl.get_game_part(event_id="77", last_minutes=2)["data"]
    assert [(p["clock"], p["team"], p["text"]) for p in data["plays"]] == [("1:58", "NY", "Field goal is good"), ("0:05", "CLE", "Field goal is no good")]
    assert data["score_before"] == {"CLE": 20, "NY": 20} and "top_scorers" not in data
    refused = nfl.get_game_part(event_id="77", period=4, player="Mahomes")
    assert refused["status"] is False and "basketball" in refused["message"]


def test_college_basketball_has_halves(game):
    data = cbb.get_game_part(event_id="77", period=1)["data"]
    assert data["part"] == "1st half"


@pytest.mark.parametrize("sport, module", [("nba", nba), ("wnba", wnba), ("cbb", cbb), ("nfl", nfl), ("cfb", cfb)])
def test_every_league_offers_it(sport, module):
    assert _REGISTRY[sport]["get_game_part"] == {"optional": ["team_id", "event_id", "period", "last_minutes", "player"]}
    first_line = module.get_game_part.__doc__.splitlines()[0]
    assert "last" in first_line and "minutes" in first_line and "team" in first_line
