from copy import deepcopy

import pytest
from scripts.repair_cases import matrix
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
