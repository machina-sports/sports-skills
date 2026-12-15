"""Capture one live NBA observation for local prototype verification only."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts.market_live import discover

from sports_skills import canonical, nba
from sports_skills.nba import _connector


def slate_day():
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def capture(out):
    def save(name, data):
        (out / name).write_text(json.dumps(data, indent=2) + "\n")

    day = slate_day()
    board = nba.get_scoreboard(date=day)
    save("scoreboard.json", board)
    rows = board["data"]["events"]
    if not rows:
        raise ValueError(f"No NBA games for {day}")
    chosen = next((row for row in rows if row["status"] == "live"), rows[0])
    # Use the same ESPN summary normalizers as get_event_summary and retain
    # the original provider response alongside this single observation.
    raw = _connector.espn_summary(_connector.SPORT_PATH, chosen["id"])
    observed = datetime.now(timezone.utc).isoformat()
    save("provider.json", raw)
    event = _connector._normalize_event(_connector._summary_event(raw))
    if event["id"] != chosen["id"] or event["game_date"] != day:
        raise ValueError("Summary does not identify the selected game")
    start = event["start_time"]
    precision = "minute" if len(start.split("T")[1].rstrip("Z")) == 5 else "second"
    observation = canonical.to_nba_observation(event, observed_at=observed, start_time_precision=precision)
    save("observation.json", observation)
    save("envelope.json", canonical.to_envelope(observation))
    markets = discover("nba", limit=3, series_limit=4)
    save("markets.json", markets)
    if not markets["status"] or markets["errors"]:
        raise ValueError("Incomplete NBA market discovery, see markets.json")


if __name__ == "__main__":
    capture(Path(sys.argv[1]))
