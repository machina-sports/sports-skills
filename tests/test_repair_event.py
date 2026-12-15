from copy import deepcopy

import pytest
from scripts.live_facts import live_event
from scripts.repair_cases import live_matrix, matrix
from scripts.repair_event import repair


@pytest.mark.parametrize("case", list(matrix()))
def test_restore(case):
    result = repair(**case)
    assert (
        result["mapping"]["data"]["source_market"]["provider_event_id"] == case["scoreboard"]["events"][0]["event_id"]
    )
    assert result["provider"]["start_time"] == case["comparison"]["data"]["start_time"]
    assert repair(**{**case, "comparison": result["mapping"]}) == result
    assert case["comparison"]["data"]["source_market"]["provider_event_id"] == "wrong"


@pytest.mark.parametrize("fault", ["duplicate", "conflict", "unknown", "entrants", "namespace", "status"])
def test_hold(fault):
    case = next(matrix())
    events = case["scoreboard"]["events"]
    if fault == "duplicate":
        events.append(dict(deepcopy(events[0]), event_id="13"))
    elif fault == "conflict":
        events[0]["id"] = "13"
    elif fault == "unknown":
        del events[0]["date"]
    elif fault == "entrants":
        case["entrant_ids"] = ["1", "9"]
    elif fault == "namespace":
        case["scoreboard"]["provider_namespace"] = "sports-skills/other"
    else:
        events[0]["status"] = "live"
    with pytest.raises(ValueError):
        repair(**case)


def test_native_espn_competition_with_missing_link():
    case = next(c for c in matrix() if c["scoreboard"]["league"] == "nba")
    source = case["comparison"]["data"]["source_market"]
    del source["provider_namespace"], source["provider_event_id"]
    board = case["scoreboard"]
    board["provider_namespace"] = "sports-skills/espn"
    event = board["events"][0]
    teams = event.pop("competitors")
    for team in teams:
        team["homeAway"] = team.pop("home_away")
    event["competitions"] = [
        {"date": event["date"], "competitors": teams, "status": {"type": {"name": "STATUS_SCHEDULED"}}}
    ]
    assert repair(**case)["mapping"]["data"]["source_market"]["espn_event_id"] == event["event_id"]
    teams[0]["home_away"] = "home"
    with pytest.raises(ValueError):
        repair(**case)


def test_past_capture_is_held():
    case = next(matrix())
    case["observed_at"] = "2026-11-01T00:00:00Z"
    with pytest.raises(ValueError, match="future"):
        repair(**case)


@pytest.mark.parametrize("source", list(live_matrix()))
def test_live_facts(source):
    result = live_event(**source)["document"]
    block = result["machina_sports_schema"]
    view = block["event_view"]
    assert view["status"] == "in_progress" and block["rights"]["prototype_only"]
    assert result["live"]["event_id"] == view["event_id"]
    assert result["live"]["observed_at"] == source["observed_at"]
    assert result["live"]["stage"] == source["scoreboard"]["events"][0]["status_detail"]
    metric = result["live"]["metric"]
    rows = source["scoreboard"]["events"][0]["competitors"]
    expected = {} if metric == "stage" else {row.get("team", row)["id"]: str(row[metric]) for row in rows}
    by_id = {row["machina_id"]: row["provider_id"] for row in block["provider_ids"]}
    assert {by_id[k]: v for k, v in result["live"]["values"].items()} == expected
    for team in view.get("participants", []):
        assert team["score"] == expected[by_id[team["id"]]]


@pytest.mark.parametrize(
    "fault", ["missing", "bad", "wrong", "duplicate", "league", "final", "stale", "future", "entrants", "progress"]
)
def test_hold_unsafe_live_observations(fault):
    source = next(live_matrix())
    events = source["scoreboard"]["events"]
    event = events[0]
    if fault == "missing":
        del event["competitors"][0]["score"]
    elif fault == "bad":
        event["competitors"][0]["score"] = True
    elif fault == "wrong":
        event["event_id"] = "other"
    elif fault == "duplicate":
        events.append(deepcopy(event))
    elif fault == "league":
        event["league"] = "other"
    elif fault == "final":
        event["status"] = "closed"
    elif fault == "stale":
        source["as_of"] = "2026-10-11T20:52:01Z"
    elif fault == "future":
        source["as_of"] = "2026-10-11T20:49:59Z"
    elif fault == "entrants":
        source["target"]["entrant_ids"] = ["1", "99"]
    else:
        event["status_detail"] = ""
    with pytest.raises(ValueError):
        live_event(**source)


def test_espn_live_clock_and_scores():
    source = next(live_matrix())
    event = source["scoreboard"]["events"][0]
    del event["status_detail"]
    event["status"] = {"type": {"state": "in", "completed": False, "shortDetail": "7:54 - 2nd"}}
    game = {"status": deepcopy(event["status"]), "competitors": event.pop("competitors")}
    event["competitions"] = [game]
    assert live_event(**source)["document"]["live"]["stage"] == "7:54 - 2nd"
    game["status"]["type"]["shortDetail"] = "6:21 - 2nd"
    with pytest.raises(ValueError):
        live_event(**source)
