"""Replay one trusted in-progress observation, independent of any betting market."""

import json
import re
import sys
from datetime import datetime, timezone
from importlib import import_module

from scripts.market_event import LEAGUES, _competition, _participants, _text, apply_start_precision, scoreboard_document
from scripts.market_live import INDIVIDUAL

from sports_skills._espn_base import espn_request
from sports_skills.canonical import to_envelope


class ObservationTimeError(ValueError):
    """A provider timestamp falls outside the verification window."""


def instant(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not result.tzinfo:
        raise ValueError("Missing capture timezone")
    return result


def phase(status):
    if isinstance(status, dict):
        kind = status["type"]
        if kind["state"] != "in" or kind["completed"] is not False:
            raise ValueError("Expected in-progress ESPN event")
        return _text(kind["shortDetail"])
    if status not in ("live", "in_progress"):
        raise ValueError("Expected in-progress event")
    return None


def live_event(target, scoreboard, observed_at, as_of):
    from scripts.repair_event import normalize

    sport, league = _competition(target["sport"], target["league"])
    namespace = target["provider_namespace"]
    if (
        not re.fullmatch(r"sports-skills/[a-z0-9_-]+", namespace)
        or scoreboard["provider_namespace"] != namespace
        or scoreboard["league"] != league
        or scoreboard.get("status", True) is not True
    ):
        raise ValueError("Provider or competition mismatch")
    age = (instant(as_of) - instant(observed_at)).total_seconds()
    if not 0 <= age <= 120:
        raise ObservationTimeError("Stale or future observation at incident time")
    event_id = _text(target["event_id"])
    (event,) = [normalize(e) for e in scoreboard["events"] if event_id in (str(e.get("id")), str(e.get("event_id")))]
    start = event["start_time"]
    if event["id"] != event_id or instant(start) > instant(observed_at):
        raise ValueError("Wrong event or future kickoff")
    (game,) = event.get("competitions", [event])
    stages = {phase(item["status"]) for item in (event, game) if "status" in item}
    if not stages:
        raise ValueError("Missing live status")
    stages.discard(None)
    for item in (event, game):
        if "status_detail" in item:
            stages.add(_text(item["status_detail"]))
        if item.get("league", league) != league or item.get("provider_namespace", namespace) != namespace:
            raise ValueError("Conflicting provider identity")
        if item.get("competition", {}).get("id", league) != league:
            raise ValueError("Conflicting competition")
    if len(stages) != 1:
        raise ValueError("Missing or inconsistent progress")
    (stage,) = stages
    if len(stage) > 80 or not stage.isprintable():
        raise ValueError("Invalid game progress")
    (rows,) = [game[k] for k in ("competitors", "leaderboard", "fighters") if k in game]
    people = _participants(rows)
    ids = {p["provider_id"] for p in people}
    expected = target["entrant_ids"]
    if (
        not isinstance(expected, list)
        or len(ids) < 2
        or len(ids) != len(people)
        or len(ids) != len(expected)
        or ids != set(expected)
    ):
        raise ValueError("Entrant mismatch")
    individual = sport in INDIVIDUAL
    if any((p["kind"] == "individual") != individual or not p["name"].isprintable() for p in people):
        raise ValueError("Invalid entrant kind or name")
    if not individual and (len(people) != 2 or {p["alignment"] for p in people} != {"home", "away"}):
        raise ValueError("Ambiguous teams")
    metric = {"motor-racing": "position", "athletics": "position", "mixed-martial-arts": "stage"}.get(sport, "score")
    readings = {}
    pattern = {
        "cricket": r"(?:yet to bat|[0-9]+(?:/(?:10|[0-9]))?(?: & [0-9]+/(?:10|[0-9]))?)",
        "golf": r"(?:E|[+-]?[0-9]+)",
        "tennis": r"[0-9]+(?:[-: ][0-9]+)*",
        "athletics": r"[1-9][0-9]*",
        "motor-racing": r"[1-9][0-9]*",
    }.get(sport, r"[0-9]+")
    for person, row in zip(people, rows):
        if metric == "stage":
            continue
        value = _text(row.get(metric))
        if len(value) > 32 or not re.fullmatch(pattern, value):
            raise ValueError("Invalid live reading")
        readings[person["provider_id"]] = value
        if metric == "score":
            person["score"] = value
    normalizer = "scripts.live_facts.live_event"
    document = scoreboard_document(
        namespace, observed_at, sport, league, event_id, start, people, normalizer, "in_progress"
    )
    apply_start_precision(document["observation"], start, normalizer)
    envelope = to_envelope(document)
    block = envelope["machina_sports_schema"]
    kind = "athlete" if individual else "team"
    values = {
        p["machina_id"]: readings[p["provider_id"]]
        for p in block["provider_ids"]
        if p["entity_type"] == kind and p["provider_id"] in readings
    }
    if len(values) != len(readings):
        raise ValueError("Incomplete canonical identity")
    live = dict(
        stage=stage, metric=metric, values=values, event_id=block["event_view"]["event_id"], observed_at=observed_at
    )
    return dict(
        provider=event,
        mapping=target,
        document=dict(
            **envelope,
            live=live,
            sport_key=sport,
            league=league,
            event_id=event_id,
            provider_namespace=namespace,
            start_time=start,
        ),
    )


def espn_cases(code, board, observed):
    for e in board["events"]:
        if e["status"]["type"]["state"] != "in":
            continue
        teams = e["competitions"][0]["competitors"]
        target = dict(
            sport=code,
            league=code,
            provider_namespace="sports-skills/espn",
            event_id=e["id"],
            entrant_ids=[r["team"]["id"] for r in teams],
        )
        source = dict(
            target=target,
            scoreboard=dict(provider_namespace="sports-skills/espn", league=code, events=[e]),
            observed_at=observed,
            as_of=observed,
        )
        live_event(**source)
        yield dict(source=source, observed={})


if __name__ == "__main__":
    (code,) = sys.argv[1:]
    if code in LEAGUES and LEAGUES[code].get("espn"):
        path = "soccer/" + LEAGUES[code]["espn"]
    elif code in {"cbb", "cfb", "nba", "wnba", "gleague", "nfl", "mlb", "nhl"}:
        path = import_module(f"sports_skills.{code}._connector").SPORT_PATH
    else:
        raise SystemExit("Supply a provider capture for this competition")
    board = espn_request(path, "scoreboard", {"groups": 50} if code == "cbb" else None)
    cases = list(espn_cases(code, board, datetime.now(timezone.utc).isoformat()))
    if not cases:
        raise SystemExit("No in-progress games")
    print(json.dumps(cases, allow_nan=False))
