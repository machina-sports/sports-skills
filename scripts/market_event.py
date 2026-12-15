"""Join scheduled sports-skills events to explicit venue contracts offline."""

import argparse
import json
import re
from pathlib import Path

from sports_skills.canonical import SCHEMA_VERSION, to_envelope
from sports_skills.canonical._vendored.observation import derive_bounds
from sports_skills.canonical.adapters import football, nba
from sports_skills.football._connector import LEAGUES, _normalize_espn_event
from sports_skills.golf._connector import _VALID_TOURS as GOLF
from sports_skills.markets._connector import SCOREBOARD_SPORTS, _game_identity, _kalshi_ticker_identity
from sports_skills.tennis._connector import _VALID_TOURS as TENNIS

# IPTC Media Topics https://cv.iptc.org/newscodes/mediatopic/
TOPICS = {
    "soccer": "20001065",
    "basketball": "20000851",
    "american-football": "20000823",
    "baseball": "20000849",
    "ice-hockey": "20000965",
    "tennis": "20001085",
    "golf": "20000940",
    "cricket": "20000888",
    "volleyball": "20001089",
    "mixed-martial-arts": "20001231",
    "athletics": "20000827",
    "motor-racing": "20000991",
    "esports": "20001183",
}
MODULES = {
    "football": "soccer",
    "nba": "basketball",
    "wnba": "basketball",
    "gleague": "basketball",
    "cbb": "basketball",
    "cfb": "american-football",
    "nfl": "american-football",
    "mlb": "baseball",
    "nhl": "ice-hockey",
    "mma": "mixed-martial-arts",
    "f1": "motor-racing",
    "xctf": "athletics",
    "cricket": "cricket",
    "volleyball": "volleyball",
    "esports": "esports",
    "tennis": "tennis",
    "golf": "golf",
}
ALIASES = {
    "soccer": "football",
    "ucl": "champions-league",
    "epl": "premier-league",
    "laliga": "la-liga",
    "seriea": "serie-a",
    "ligue1": "ligue-1",
    "worldcup": "world-cup",
}
TOURS = {"football": LEAGUES, "golf": GOLF, "tennis": TENNIS}


def _text(value):
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("Missing identifier or name")
    return value


def _competition(code, league):
    key = ALIASES.get(code, code)
    module = next((m for m, tours in TOURS.items() if key in tours), key)
    if module not in MODULES:
        raise ValueError("Unknown sports-skills sport")
    if module in TOURS:
        if key == module:
            key = league
        if key not in TOURS[module]:
            raise ValueError("Unknown league or tour")
    elif module in {"cricket", "esports", "volleyball", "xctf", "mma"}:
        key = _text(league)
    if league and key != league:
        raise ValueError("Conflicting competition")
    return MODULES[module], key


def _participants(rows):
    players = []
    for row in rows:
        team = row.get("team")
        if isinstance(team, str):
            team = {"id": row["team_id"], "name": team}
        entity = team or row.get("athlete") or row
        if "driver_id" in row:
            entity = {"id": row["driver_id"], "name": row["full_name"]}
        elif "fighter_id" in row:
            entity = {"id": row["fighter_id"], "name": row["fighter"]}
        elif "athlete_id" in row:
            entity = {"id": row["athlete_id"], "name": row["name"]}
        participant = {
            "kind": "team" if team else "individual",
            "provider_id": _text(entity.get("id")),
            "name": _text(entity.get("displayName") or entity.get("name")),
        }
        if team:
            participant["alignment"] = _text(row.get("homeAway") or row.get("home_away") or row.get("qualifier"))
        players.append(participant)
    return players


def _contracts(source, code, event, start):
    if source["venue"] == "polymarket":
        _text(source.get("event_slug"))
    if source.get("market_tickers") and code in SCOREBOARD_SPORTS:
        if source["venue"] != "kalshi":
            raise ValueError("Unexpected Kalshi tickers")
        identity = _game_identity({"competitors": event["competitors"], "game_info": {"start_time": start}})
        if not identity or len(source["market_tickers"]) != 2:
            raise ValueError("Expected two team markets")
        contracts = {}
        for side in ("home", "away"):
            (ticker,) = [t for t in source["market_tickers"] if not _kalshi_ticker_identity(t, code, identity, side)]
            contracts[side] = ticker
    elif "market_id" in source:
        # One Polymarket contract can carry both outcomes.
        contracts = {"market": _text(source["market_id"])}
    else:
        contracts = source["contracts"]
    if not isinstance(contracts, dict) or not contracts or len(set(contracts.values())) != len(contracts):
        raise ValueError("Ambiguous market contracts")
    if code == "ucl" and set(contracts) != {"home", "draw", "away"}:
        raise ValueError("Incomplete three-way market")
    for side, contract in contracts.items():
        _text(side)
        if not isinstance(contract, str) or not contract.strip():
            raise ValueError("Invalid contract")
        if source["venue"] == "kalshi" and not contract.startswith(source["event_id"] + "-"):
            raise ValueError("Wrong Kalshi event")
    return contracts


def scoreboard_document(
    namespace, observed_at, sport, league, event_id, start, participants, normalizer, status, league_name=None
):
    observation = {
        "provider": {"namespace": namespace, "family": "open-data"},
        "observed_at": observed_at,
        "rights": dict(football.RIGHTS),
        "adapter": {
            "name": normalizer,
            "version": "1",
            "source_refs": [{"kind": "endpoint-class", "value": namespace.split("/", 1)[1] + "/scoreboard"}],
        },
        "sport": {"medtop": TOPICS[sport], "key": sport},
        "competition": {
            "provider_id": league,
            "name": league_name or league,
            "resolution_method": "declared",
        },
        "event": {"provider_id": event_id, "status": status, "start_time": start},
        "participants": participants,
    }
    return {"schema_version": SCHEMA_VERSION, "observation": observation}


def apply_start_precision(observation, start, normalizer):
    adapter = observation["adapter"]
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
                "normalizer": normalizer,
                "adapter": f"{adapter['name']}@{adapter['version']}",
                "canonical_version": nba.CANONICAL_VERSION,
                "derivation": "declared_precision_interval",
            },
        }


def market_event(comparison, scoreboard, *, observed_at):
    """Preserve provider identity and keep venue prices outside the schema."""
    data = comparison.get("data") or {}
    source = data.get("source_market") or {}
    code = data.get("sport")
    sport, league = _competition(code, data.get("league"))
    event_id = _text(data.get("event_id"))
    native_link = "espn_event_id" in source
    namespace = "sports-skills/espn" if native_link else _text(source.get("provider_namespace"))
    if (
        comparison.get("status") is not True
        or source.get("sport") != code
        or source.get("venue") not in ("kalshi", "polymarket")
        or event_id != source.get("espn_event_id" if native_link else "provider_event_id")
        or (native_link and not event_id.isdigit())
        or not re.fullmatch(r"sports-skills/[a-z0-9_-]+", namespace)
        or (native_link and ("provider_event_id" in source or "provider_namespace" in source))
    ):
        raise ValueError("Expected a resolved market for this provider and event")
    if code == "ucl" and (source.get("market_type"), source.get("settlement_period")) != (
        "three_way_moneyline",
        "regulation",
    ):
        raise ValueError("Expected a regulation UCL market")
    board = scoreboard["data"] if scoreboard.get("status") is True else scoreboard
    if scoreboard.get("status") is False:
        raise ValueError("Failed capture")
    captured_league = board.get("league", league if native_link else None)
    captured_namespace = board.get("provider_namespace", namespace if native_link else None)
    if sport == "cricket" and board.get("series") and str(board["series"]["series_id"]) != league:
        raise ValueError("Conflicting cricket series")
    if captured_league != league or captured_namespace != namespace:
        raise ValueError("Conflicting competition or provider")
    matches = [e for e in board["events"] if str(e.get("id", e.get("event_id"))) == event_id]
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching event")
    event = matches[0]
    if event.get("competition", {}).get("id", league) != league:
        raise ValueError("Conflicting event competition")
    (game,) = event.get("competitions", [event])
    status = game.get("status", event.get("status"))
    if isinstance(status, dict):
        status = status["type"]["name"]
    if status not in ("STATUS_SCHEDULED", "not_started", "scheduled"):
        raise ValueError("Only scheduled games are supported")
    start = _text(data.get("start_time"))
    if (
        game.get("date") or event.get("start_time") or event.get("start_date") or event.get("date")
    ) != start or event.get("date", start) != start:
        raise ValueError("Conflicting kickoff times")
    if sport == "soccer" and native_link and "competitions" in event:
        normalizer = "sports_skills.football._connector._normalize_espn_event"
        native = _normalize_espn_event(event, league)
        native.pop("scores", None)
        native.pop("odds", None)
        for team in native["competitors"]:
            team.pop("score", None)
        document = football.to_observation(native, observed_at=observed_at)
        observation = document["observation"]
        observation["adapter"]["source_refs"] = [{"kind": "endpoint-class", "value": "espn/scoreboard"}]

    else:
        participants = _participants(game.get("competitors") or game.get("leaderboard") or game.get("fighters") or [])
        normalizer = "scripts.market_event.market_event"
        document = scoreboard_document(
            namespace,
            observed_at,
            sport,
            league,
            event_id,
            start,
            participants,
            normalizer,
            "not_started",
            board.get("league_name"),
        )
        observation = document["observation"]
    teams = [p for p in observation["participants"] if p["kind"] == "team"]
    if len({p["provider_id"] for p in observation["participants"]}) != len(observation["participants"]):
        raise ValueError("Duplicate participants")
    if (
        sport in {"soccer", "american-football", "basketball", "ice-hockey", "baseball", "volleyball", "cricket"}
        and not teams
    ):
        raise ValueError("Expected team identities")
    if teams:
        if len(teams) != len(observation["participants"]):
            raise ValueError("Mixed participant types")
        if len(teams) != 2 or {p["alignment"] for p in teams} != {"home", "away"}:
            raise ValueError("Expected distinct home and away teams")
        for p in teams:
            if p["name"] != data[p["alignment"] + "_team"]:
                raise ValueError("Conflicting participants")
    apply_start_precision(observation, start, normalizer)
    context = {k: data[k] for k in ("sport", "event_id", "start_time", "home_team", "away_team") if k in data}
    context.update(
        event_id=event_id,
        league=league,
        sport_key=sport,
        provider_namespace=namespace,
        source_market={
            **source,
            "event_id": _text(source.get("event_id")),
            "contracts": _contracts(source, code, event, start),
        },
    )
    return {"status": True, "data": {**context, **to_envelope(document)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path)
    parser.add_argument("scoreboard", type=Path)
    parser.add_argument("--observed-at", required=True, help="Timestamp of the event capture")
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
