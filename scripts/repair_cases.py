"""Synthetic provider captures for offline cross-repository rehearsals."""

from scripts.market_event import GOLF, LEAGUES, MODULES, TENNIS

from sports_skills.cricket._cricsheet import _COMPETITIONS
from sports_skills.volleyball import LEAGUES as VOLLEYBALL

START = "2026-10-11T20:25Z"
OBSERVED = "2026-10-01T12:00:00Z"
OPEN_LEAGUES = {"mma": "ufc", "cricket": "ipl", "esports": "dota2", "volleyball": "nevobo", "xctf": "ncaa-xc"}
INDIVIDUAL = {"mma", "f1", "xctf", *GOLF, *TENNIS}


def capture(code):
    league = OPEN_LEAGUES.get(code, code)
    namespace = "sports-skills/fixture"
    source = {
        "venue": "polymarket",
        "event_slug": "fixture-12",
        "event_id": "345",
        "sport": code,
        "market_id": "540",
        "provider_namespace": namespace,
        "provider_event_id": "12",
    }
    data = {"sport": code, "league": league, "event_id": "12", "start_time": START, "source_market": source}
    event = {"id": "12", "start_time": START, "status": "not_started"}
    if code in INDIVIDUAL:
        event["competitors"] = [
            {"id": str(i), "name": f"Player {i}"} for i in range(1, 4 if code in GOLF or code in ("f1", "xctf") else 3)
        ]
    else:
        data.update(home_team="Home", away_team="Away")
        event["competitors"] = [
            {"team": {"id": str(i), "name": side.title()}, "home_away": side}
            for i, side in enumerate(("away", "home"), 1)
        ]
    return {"status": True, "data": data}, {"provider_namespace": namespace, "league": league, "events": [event]}


CASES = sorted((set(MODULES) - {"football", "tennis", "golf"}) | set(LEAGUES) | GOLF | TENNIS)


def matrix():
    extra = {"cricket": _COMPETITIONS, "volleyball": VOLLEYBALL, "esports": ["dota2", "lol"]}
    serial = 1000
    for code in CASES:
        for league in sorted(extra.get(code, [OPEN_LEAGUES.get(code, code)])):
            comparison, board = capture(code)
            data = comparison["data"]
            data["league"] = board["league"] = league
            event = board["events"][0]
            # Independent entrant keys from the verified listing, never from the incident.
            keys = [r.get("team", r)["id"] for r in event["competitors"]]
            event["date"] = event.pop("start_time")
            serial += 1
            del event["id"]
            event["event_id"] = str(serial)
            market = data["source_market"]
            market.update(event_id=str(serial + 1000), market_id=str(serial + 2000), event_slug=f"case-{serial}")
            data.pop("event_id")
            data["source_market"]["provider_event_id"] = "wrong"
            yield dict(comparison=comparison, scoreboard=board, entrant_ids=keys, observed_at=OBSERVED)
