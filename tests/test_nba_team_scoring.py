"""Recent scoring must use exactly the requested team's completed games."""

import pytest

from sports_skills import cli, nba
from sports_skills.nba import _connector


def event(event_id, status="closed"):
    return {
        "id": str(event_id),
        "status": status,
        "start_ts": event_id,
        "game_date": f"2026-01-{event_id:02d}",
        "competitors": [
            {"team": {"id": "9", "abbreviation": "OPP"}, "score": "45"},
            {"team": {"id": "7", "abbreviation": "TST"}, "score": "30"},
        ],
    }


def summary(event_id):
    def row(player_id, points):
        return {"athlete": {"id": player_id, "displayName": "Same Name"}, "stats": ["12", str(points)]}

    rows = [row("1", 15), row("2", 15)] if event_id == "3" else [row("2", 30)]
    rows.append({"didNotPlay": True, "stats": []})
    return {
        "header": {"id": event_id, "competitions": [{"status": {"type": {"completed": True}}}]},
        "boxscore": {
            "players": [
                {"team": {"id": "9"}, "statistics": [{"labels": ["MIN", "PTS"], "athletes": [row("3", 45)]}]},
                {"team": {"id": "7"}, "statistics": [{"labels": ["MIN", "PTS"], "athletes": rows}]},
            ]
        },
    }


@pytest.fixture
def reads(monkeypatch):
    schedule = {"team": {"id": "7"}, "season": 2026, "events": [event(2), event(4, "live"), event(1), event(3)]}
    boxes = {i: summary(i) for i in ("2", "3")}
    calls = []

    def read(request):
        calls.append(request["params"])
        return schedule

    def box(path, event_id, max_retries):
        assert max_retries == 0
        calls.append(event_id)
        return boxes[event_id]

    monkeypatch.setattr(_connector, "get_team_schedule", read)
    monkeypatch.setattr(_connector, "espn_summary", box)
    return schedule, boxes, calls


def test_recent_leaders_and_totals_by_id(reads):
    schedule, _, calls = reads
    schedule["events"][0]["competitors"][0]["score"] = "28"
    data = nba.get_team_scoring(team_id="7", limit=2, season=2026)["data"]
    assert calls == [{"team_id": "7", "season": 2026, "season_type": "all"}, "3", "2"]
    assert [g["event_id"] for g in data["games"]] == ["3", "2"]
    assert [g["result"] for g in data["games"]] == ["L", "W"]
    assert (data["wins"], data["losses"]) == (1, 1)
    assert data["players"][0]["by_event"] == {"3": 15, "2": 30}
    assert {p["player_id"] for p in data["games"][0]["leaders"]} == {"1", "2"}
    assert [p["points"] for p in data["games"][1]["leaders"]] == [30]
    assert [(p["player_id"], p["points"], p["games_played"]) for p in data["players"]] == [
        ("2", 45, 2),
        ("1", 15, 1),
    ]


def test_selected_season_type_and_single_game(reads):
    data = nba.get_team_scoring(team_id="7", limit=1, season_type="postseason")["data"]
    assert reads[2] == [{"team_id": "7", "season": None, "season_type": "postseason"}, "3"]
    assert data["season_type"] == "postseason"
    assert len(data["games"]) == 1


def test_team_id_must_be_numeric(reads):
    assert not nba.get_team_scoring(team_id="TST")["status"]
    assert not reads[2]


@pytest.mark.parametrize("limit", [0, -1, 11, 2.5, True])
def test_bounded_before_network(reads, limit):
    assert not nba.get_team_scoring(team_id="7", limit=limit)["status"]
    assert not reads[2]


def test_short_schedule_no_partial_totals(reads):
    result = nba.get_team_scoring(team_id="7")
    assert not result["status"] and "3" in result["message"]
    assert len(reads[2]) == 1


@pytest.mark.parametrize("fault", ["missing", "event", "live", "team", "duplicate", "score", "athlete", "schedule"])
def test_missing_or_unverified_game_never_replaced_by_older_game(reads, fault):
    schedule, boxes, calls = reads
    box = boxes["2"]
    team = box["boxscore"]["players"][1]
    rows = team["statistics"][0]["athletes"]
    if fault == "missing":
        boxes["2"] = None
    elif fault == "event":
        box["header"]["id"] = "11"
    elif fault == "live":
        box["header"]["competitions"][0]["status"]["type"]["completed"] = False
    elif fault == "team":
        team["team"]["id"] = "8"
    elif fault == "duplicate":
        rows.append(rows[0])
    elif fault == "score":
        rows[0]["stats"][1] = "29"
    elif fault == "athlete":
        del rows[0]["athlete"]["id"]
    else:
        schedule["team"]["id"] = "9"
    result = nba.get_team_scoring(team_id="7", limit=2)
    assert not result["status"] and not result.get("data")
    assert "1" not in calls


def test_agent_schemas():
    tools = {t["command"]: t for t in cli._generate_schema("nba")["tools"]}
    scoring = tools["get_team_scoring"]["parameters"]
    assert scoring["required"] == ["team_id"]
    assert scoring["properties"]["limit"]["type"] == "integer"
    log = tools["get_player_game_log"]["parameters"]["properties"]
    assert "game_date" in log["sort_by"]["description"]
    assert "totalRebounds" in log["fields"]["description"]
    event = next(t for t in cli._generate_schema("kalshi")["tools"] if t["command"] == "get_event")
    assert "with_nested_markets" in event["description"]
