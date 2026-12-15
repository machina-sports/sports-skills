"""Rebuild a scheduled binding from trusted venue entrants and a provider capture."""

import json
import sys
from copy import deepcopy
from datetime import datetime

from scripts.market_event import _participants, _text, market_event


def normalize(event):
    """Accept known wire aliases only. Retain native fields for ESPN adapters."""
    event = deepcopy(event)
    (game,) = event.get("competitions", [event])
    for target, aliases in (("id", ("id", "event_id")), ("start_time", ("start_time", "start_date", "date"))):
        values = {_text(event[k]) for k in aliases if k in event}
        if target == "start_time" and "date" in game:
            values.add(_text(game["date"]))
        if len(values) != 1:
            raise ValueError(f"Missing or conflicting {target}")
        event[target] = values.pop()
    for row in game.get("competitors", []):
        roles = {_text(row[k]) for k in ("homeAway", "home_away", "qualifier") if k in row}
        if len(roles) > 1:
            raise ValueError("Conflicting entrant alignment")
        if roles:
            row["home_away"] = roles.pop()
    return event


def repair(comparison, scoreboard, entrant_ids, observed_at):
    comparison = deepcopy(comparison)
    board = deepcopy(scoreboard)
    data = comparison["data"]
    source = data["source_market"]
    if not isinstance(entrant_ids, list) or len(entrant_ids) < 2:
        raise ValueError("Independent listing entrant IDs required")
    keys = {_text(k) for k in entrant_ids}
    if len(keys) != len(entrant_ids):
        raise ValueError("Duplicate listing entrant")
    if "status" in board and board["status"] is not True:
        raise ValueError("Failed provider capture")
    raw = board["data"] if "status" in board else board
    if raw["league"] != data["league"]:
        raise ValueError("Wrong competition")
    start = datetime.fromisoformat(data["start_time"].replace("Z", "+00:00"))
    observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    if not start.tzinfo or not observed.tzinfo or start <= observed:
        raise ValueError("Expected a future start at capture time")
    raw["events"] = [normalize(e) for e in raw["events"]]
    matches = []
    for event in raw["events"]:
        if event["start_time"] != data["start_time"]:
            continue
        (game,) = event.get("competitions", [event])
        people = _participants(game.get("competitors") or game.get("leaderboard") or game.get("fighters") or [])
        if {p["provider_id"] for p in people} == keys:
            matches.append(event)
    if len(matches) != 1:
        raise ValueError("Expected one event matching kickoff and entrants")
    event = matches[0]
    (game,) = event.get("competitions", [event])
    for entry in (event, game):
        if "status" in entry:
            status = entry["status"]
            if isinstance(status, dict):
                status = status["type"]["name"]
            if status not in ("not_started", "scheduled", "STATUS_SCHEDULED"):
                raise ValueError("Conflicting provider status")
    field = (
        "espn_event_id"
        if raw["provider_namespace"] == "sports-skills/espn" and "provider_namespace" not in source
        else "provider_event_id"
    )
    source[field] = data["event_id"] = event["id"]
    document = market_event(comparison, board, observed_at=observed_at)["data"]
    return dict(provider=event, mapping=comparison, document=document)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--url":
        from scripts.market_live import resolve

        capture = {}
        result = resolve(sys.argv[2], capture=capture)
        if not result["context"]:
            raise SystemExit(result["context_error"])
        repair(**capture)
        print(json.dumps([dict(source=capture, observed={})], allow_nan=False))
        raise SystemExit
    from scripts.live_facts import live_event

    if sys.argv[1:] == ["--live-matrix"]:
        from scripts.repair_cases import live_matrix

        cases = list(live_matrix())
    elif sys.argv[1:] == ["--matrix"]:
        from scripts.repair_cases import matrix

        cases = list(matrix())
    else:
        cases = json.load(sys.stdin)
    print(
        json.dumps([dict(source=c, **(live_event if "target" in c else repair)(**c)) for c in cases], allow_nan=False)
    )
