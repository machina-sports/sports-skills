"""Join a pregame UCL comparison to its captured ESPN scoreboard, offline."""

import argparse
import json
import re
from pathlib import Path

from sports_skills.canonical import to_envelope
from sports_skills.canonical._vendored.observation import derive_bounds
from sports_skills.canonical.adapters import football
from sports_skills.football._connector import _normalize_espn_event


def market_event(comparison, scoreboard, *, observed_at):
    """Return the minimal market reference and the existing Machina event envelope."""
    data = comparison.get("data") or {}
    source = data.get("source_market") or {}
    event_id = data.get("event_id")
    if (
        comparison.get("status") is not True
        or data.get("sport") != "ucl"
        or source.get("sport") != "ucl"
        or source.get("venue") not in ("kalshi", "polymarket")
        or source.get("settlement_period") != "regulation"
        or source.get("market_type") != "three_way_moneyline"
        or not isinstance(event_id, str)
        or not event_id.isdigit()
        or event_id != source.get("espn_event_id")
    ):
        raise ValueError("Expected a resolved UCL regulation market")
    matches = [event for event in scoreboard["events"] if event.get("id") == event_id]
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching ESPN event")
    event = matches[0]
    (competition,) = event["competitions"]
    if competition["status"]["type"]["name"] != "STATUS_SCHEDULED":
        raise ValueError("Only scheduled games are supported")
    native = _normalize_espn_event(event, "champions-league")
    start = native["start_time"]
    if start != data["start_time"] or event.get("date", start) != start:
        raise ValueError("Conflicting kickoff times")
    # The normalizer defaults absent scores to zero. Keep the event free of
    # pregame scores and independent of any provider's betting quotes.
    native.pop("scores", None)
    native.pop("odds", None)
    for team in native["competitors"]:
        if team["team"]["name"] != data[team["qualifier"] + "_team"]:
            raise ValueError("Conflicting participants")
        team.pop("score", None)
    document = football.to_observation(native, observed_at=observed_at)
    observation = document["observation"]
    observation["adapter"]["source_refs"] = [{"kind": "endpoint-class", "value": "espn/scoreboard"}]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})", start):
        lower, upper = derive_bounds(start, "minute")
        game = observation["event"]
        game["temporal_evidence"] = {
            "kind": "start",
            "source_value": game.pop("start_time"),
            "precision": "minute",
            "lower_inclusive": lower,
            "upper_exclusive": upper,
            "provenance": {
                "normalizer": "sports_skills.football._connector._normalize_espn_event",
                "adapter": f"{football.ADAPTER_NAME}@{football.ADAPTER_VERSION}",
                "canonical_version": "0.2.0",
                "derivation": "declared_precision_interval",
            },
        }
    context = {k: data[k] for k in ("sport", "event_id", "start_time", "home_team", "away_team", "source_market")}
    return {"status": True, "data": {**context, **to_envelope(document)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path)
    parser.add_argument("scoreboard", type=Path)
    parser.add_argument("--observed-at", required=True, help="Timestamp of the ESPN capture")
    args = parser.parse_args()
    try:
        result = market_event(
            json.loads(args.comparison.read_text(encoding="utf-8")),
            json.loads(args.scoreboard.read_text(encoding="utf-8")),
            observed_at=args.observed_at,
        )
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
