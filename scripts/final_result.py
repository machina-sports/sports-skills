"""Validate a captured compact NBA final for local editorial rehearsal only."""

import json
import re
import sys
from pathlib import Path

from scripts.live_facts import instant

from sports_skills.canonical._vendored.ids import surrogate_resolver


def final_result(game, as_of):
    approved = json.loads((Path(__file__).parents[1] / "tests/fixtures/nba-feed-game.json").read_text())
    ref = game["machina_event"]
    provider = ref["provider_namespace"]
    key = ref["provider_id"]
    observed = instant(ref["observed_at"])
    if not 0 <= (instant(as_of) - observed).total_seconds() <= 120 or instant(game["start_time"]) > observed:
        raise ValueError("Observation outside freshness window")
    if (
        game["sport"] != "nba"
        or game["league"] != "NBA"
        or game["phase"] != "final"
        or game["status"] != "closed"
        or instant(game["start_time"]) != instant(approved["start_time"])
        or ref["schema_version"] != "machina-sports-schema/1"
        or ref["profile"] != "machina-iptc-profile/1.2"
        or provider != "sports-skills/espn"
        or not re.fullmatch(r"[0-9]+", key)
        or game["id"] != "nba:" + key
        or game["event_id"] != key
        or ref["event_id"] != surrogate_resolver(provider)("event", key)
    ):
        raise ValueError("Inconsistent final or identity")
    rights = ref["rights"]
    if (
        rights.get("prototype_only") is not False
        or rights.get("commercial_use") is not True
        or rights.get("data_class") != "synthetic"
    ):
        raise ValueError("Only the simulated clearance profile is supported")
    teams = [game[side]["name"] for side in ("home", "away")]
    score = [game[side]["score"] for side in ("home", "away")]
    if (
        teams != [approved[side]["name"] for side in ("home", "away")]
        or key != approved["event_id"]
        or set(ref) != set(approved["machina_event"])
        or set(rights) != set(approved["machina_event"]["rights"])
        or score[0] == score[1]
        or any(type(n) is not int or n < 0 for n in score)
    ):
        raise ValueError("Invalid participants or NBA final")
    return {"machina_event": ref, "teams": teams, "score": score, "status": "closed"}


if __name__ == "__main__":
    print(json.dumps(final_result(json.load(sys.stdin), sys.argv[1]), sort_keys=True))
