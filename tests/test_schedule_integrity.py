"""Provider-boundary tests for team schedules and exact recent-game windows."""

import importlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from sports_skills import _espn_base, nba
from sports_skills.nba import _connector

LEAGUES = ["nba", "wnba", "cbb", "cfb", "gleague", "nfl", "nhl", "mlb", "football"]


def game():
    competition = {
        "id": "101",
        "date": "2026-01-02T17:00Z",
        "status": {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}},
        "competitors": [
            {"team": {"id": "7"}, "score": {"value": 30, "displayValue": "30"}, "homeAway": "home"},
            {"team": {"id": "9"}, "score": "29", "homeAway": "away"},
        ],
    }
    return {"id": "101", "date": competition["date"], "competitions": [competition]}


def schedule(monkeypatch, league, events, **extra):
    connector = importlib.import_module(f"sports_skills.{league}._connector")

    def read(sport_path, resource, params, **kwargs):
        if (params or {}).get("fixture") or (params or {}).get("seasontype") == 3:
            return {"events": []}
        return {"team": {"id": "7"}, "events": events, **extra}

    monkeypatch.setattr(_espn_base, "espn_request", read)
    if hasattr(connector, "espn_request"):
        monkeypatch.setattr(connector, "espn_request", read)
    if league == "football":
        monkeypatch.setattr(connector, "_espn_request", read)
    return connector.get_team_schedule(
        {"params": {"team_id": "7", "season": 2026, "season_year": 2026, "league_slug": "premier-league"}}
    )


@pytest.mark.parametrize("league", LEAGUES)
def test_accepts_verified_final(monkeypatch, league):
    result = schedule(monkeypatch, league, [game()])
    assert not result.get("error"), result
    assert result["events"][0]["status"] == "closed"


@pytest.mark.parametrize("league", LEAGUES)
@pytest.mark.parametrize(
    "fault",
    [
        "missing row",
        "event",
        "team",
        "undefined",
        "score",
        "opposite",
        "unknown",
        "conflict",
        "duplicate",
        "partial",
        "wrong year",
        "event year",
        "next team",
        "explicit partial",
        "competitor identity",
    ],
)
def test_bad_newer_result_cannot_promote_an_older_game(monkeypatch, league, fault):
    older = game()
    older["id"] = older["competitions"][0]["id"] = "100"
    older["date"] = older["competitions"][0]["date"] = "2026-01-01T17:00Z"
    event = game()
    rows = [older, event]
    comp = event["competitions"][0]
    extra = {}
    if fault == "missing row":
        event["competitions"] = []
    elif fault == "event":
        comp["id"] = "201"
    elif fault == "team":
        comp["competitors"][0]["team"]["id"] = "8"
    elif fault == "undefined":
        del comp["competitors"][0]["score"]
    elif fault == "score":
        comp["competitors"][0]["score"]["displayValue"] = "28"
    elif fault == "opposite":
        comp["status"]["type"]["completed"] = False
    elif fault == "unknown":
        comp["status"]["type"] = {"name": "STATUS_UNCLASSIFIED"}
    elif fault == "conflict":
        event["status"] = {"type": {"name": "STATUS_SCHEDULED"}}
    elif fault == "duplicate":
        rows.append(deepcopy(event))
    elif fault == "partial":
        extra["coverage"] = {"completeness": "partial"}
    elif fault == "explicit partial":
        extra["partial"] = True
    elif fault == "next team":
        comp["status"]["type"] = {"name": "STATUS_SCHEDULED", "completed": False}
        comp["competitors"][0]["team"]["id"] = "11"
    elif fault == "competitor identity":
        comp["competitors"][0]["id"] = "11"
    elif fault == "event year":
        extra["requestedSeason"] = {"year": 2026}
        event["season"] = {"year": 2025}
    else:
        extra["requestedSeason"] = {"year": 2025}
    result = schedule(monkeypatch, league, rows, **extra)
    assert result.get("error") and not result.get("last_game") and not result.get("events")


@pytest.mark.parametrize("league", ["football", "nfl", "mlb", "nhl", "nba"])
def test_draws_and_shutouts(monkeypatch, league):
    event = game()
    comp = event["competitions"][0]
    if league == "football":
        comp["status"]["type"]["name"] = "STATUS_FULL_TIME"
    comp["competitors"][0]["score"] = 1 if league in ("mlb", "nhl") else 0
    comp["competitors"][1]["score"] = "0"
    result = schedule(monkeypatch, league, [event])
    if league == "nba":
        assert result["error"]
    else:
        assert result["events"][0]["status"] == "closed"


@pytest.mark.parametrize(
    "meta", [{"pageCount": 2}, {"pageIndex": 2}, {"totalCount": 3}, {"nextPage": 2}, {"hasMore": True}]
)
def test_page_gap_is_not_a_complete_window(monkeypatch, meta):
    assert schedule(monkeypatch, "nba", [game()], **meta)["error"]


def test_phase_overlap_must_be_consistent():
    row = game()
    other = deepcopy(row)
    pages = [{"events": [row]}, {"events": [other]}]
    assert _espn_base.merge_schedule_pages(pages, "7")["events"] == [row]
    other["competitions"][0]["competitors"][0]["score"] = "28"
    assert _espn_base.merge_schedule_pages(pages, "7")["error"]


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "wrong opponent",
        "opposite result",
        "missing teams",
        "winner",
        "date",
        "game",
        "status",
        "null linescores",
        "no status",
        "header status",
    ],
)
def test_nba_reconciles_both_teams_on_recorded_box(monkeypatch, fault):
    box = json.loads((Path(__file__).parent / "fixtures" / "nba_summary_401859967.json").read_text())
    event = deepcopy(box["header"])
    event["date"] = event["competitions"][0]["date"]
    comp = box["header"]["competitions"][0]
    comp["competitors"].reverse()  # IDs determine orientation.
    if fault == "wrong opponent":
        comp["competitors"][1]["team"]["id"] = "11"
    elif fault == "opposite result":
        comp["competitors"][1]["score"] = "99"
    elif fault == "missing teams":
        del comp["competitors"]
    elif fault == "winner":
        comp["competitors"][1]["winner"] = True
    elif fault == "date":
        comp["date"] = "2026-01-01T01:00Z"
    elif fault == "game":
        comp["id"] = "123"
    elif fault == "status":
        comp["status"]["type"]["state"] = "in"
    elif fault == "null linescores":
        event["competitions"][0]["competitors"][0]["linescores"] = None
    elif fault == "header status":
        box["header"]["status"] = {"type": {"name": "STATUS_SCHEDULED", "completed": False}}
    elif fault == "no status":
        del event["competitions"][0]["status"]["type"]["name"]

    def read(*args, **kwargs):
        return {"team": {"id": "18"}, "events": [event], "season": {"year": 2026}}

    monkeypatch.setattr(_espn_base, "espn_request", read)
    monkeypatch.setattr(_connector, "espn_summary", lambda *args, **kwargs: box)
    result = nba.get_team_scoring(team_id="18", limit=1, season=2026, season_type="postseason")
    if fault:
        assert not result["status"] and not result["data"]
    else:
        assert result["status"], result
        (verified,) = result["data"]["games"]
        assert (verified["result"], verified["team_score"], verified["opponent_score"]) == ("W", 94, 90)
        assert verified["leaders"][0]["name"] == "Jalen Brunson"
        assert verified["leaders"][0]["points"] == 45


def test_missing_soccer_fixtures_marks_results_partial(monkeypatch):
    from sports_skills.football import _connector as soccer

    def read(league, resource, params, **kwargs):
        return {"error": True} if params.get("fixture") else {"events": [game()]}

    monkeypatch.setattr(soccer, "_espn_request", read)
    result = soccer.get_team_schedule({"params": {"team_id": "7", "league_slug": "premier-league"}})
    assert result["coverage"]["completeness"] == "partial"
    assert result["events"][0]["status"] == "closed"


def test_no_ordering_for_ambiguous_finals():
    rows = [
        {"id": event_id, "status": "closed", "start_ts": 123, "start_time": "2026-01-01T00:00Z"}
        for event_id in ("11", "12")
    ]
    assert _espn_base.schedule_bookends(rows)["last_game"] is None
    with pytest.raises(ValueError):
        _espn_base.latest_completed_games({"team": {"id": "7"}, "events": rows}, "7", 1)


def test_phase_and_season_must_agree_with_selection(monkeypatch):
    event = game()
    event["season"] = {"year": 2026, "type": 2}
    monkeypatch.setattr(_espn_base, "espn_request", lambda *args: {"events": [event]})
    assert _espn_base.espn_team_schedule("basketball/nba", "7", 2026, "postseason")["error"]
    assert _espn_base.espn_team_schedule("basketball/nba", "7", 2026, "regular")["events"] == [event]
    assert _espn_base.merge_schedule_pages(
        [{"events": [event]}, {"requestedSeason": {"year": 2027}, "events": []}], "7"
    )["error"]


def test_a_later_clash_does_not_hide_the_next_game():
    """Unconfirmed dates can put two far-off games at one time (Palmeiras, 2027-02-17)."""
    rows = [
        {"id": "1", "status": "closed", "start_time": "2026-01-01T00:00Z"},
        {"id": "2", "status": "closed", "start_time": "2026-01-01T00:00Z"},
        {"id": "3", "status": "closed", "start_time": "2026-02-01T00:00Z"},
        {"id": "4", "status": "not_started", "start_time": "2027-01-10T20:00Z"},
        {"id": "5", "status": "not_started", "start_time": "2027-02-17T20:00Z"},
        {"id": "6", "status": "not_started", "start_time": "2027-02-17T20:00Z"},
    ]
    ends = _espn_base.schedule_bookends(rows)
    assert ends["last_game"]["id"] == "3" and ends["next_game"]["id"] == "4"
    assert _espn_base.schedule_bookends(rows[4:])["next_game"] is None
    assert _espn_base.schedule_bookends(rows[:2])["last_game"] is None
