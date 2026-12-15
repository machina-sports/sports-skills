"""Cross-sport scheduled-event joins. All venue bindings here are synthetic."""

from importlib import import_module

import pytest
from scripts.market_event import GOLF, LEAGUES, MODULES, TENNIS, market_event

from sports_skills.markets._connector import POLYMARKET_SPORTS, SCOREBOARD_SPORTS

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


@pytest.mark.parametrize("code", CASES)
def test_all_scheduled_competitions(code):
    comparison, board = capture(code)
    data = market_event(comparison, board, observed_at=OBSERVED)["data"]
    schema = data["machina_sports_schema"]
    view = schema["event_view"]
    assert view["sport"] == MODULES.get(code, "golf" if code in GOLF else "tennis" if code in TENNIS else "soccer")
    assert len(view["players" if code in INDIVIDUAL else "participants"]) == len(board["events"][0]["competitors"])
    assert data["source_market"]["contracts"] == {"market": "540"}
    assert schema["rights"]["prototype_only"] and not schema["rights"]["commercial_use"]
    assert any(
        row["provider_id"] == board["league"] and row["machina_id"] == view["competition"]["id"]
        for row in schema["provider_ids"]
    )


@pytest.mark.parametrize("code", sorted(POLYMARKET_SPORTS))
def test_market_league_aliases(code):
    from scripts.market_event import ALIASES

    comparison, board = capture(ALIASES.get(code, code))
    data = comparison["data"]
    data["sport"] = data["source_market"]["sport"] = code
    if code == "ucl":
        source = data["source_market"]
        source.pop("market_id")
        source.update(
            market_type="three_way_moneyline",
            settlement_period="regulation",
            contracts={"home": "1", "draw": "2", "away": "3"},
        )
    assert market_event(comparison, board, observed_at=OBSERVED)["data"]["league"] == board["league"]


@pytest.mark.parametrize("code", sorted(SCOREBOARD_SPORTS | {"gleague"}))
def test_actual_scoreboard_normalizers(code):
    comparison, _ = capture(code)
    data = comparison["data"]
    data["source_market"] = dict(
        venue="polymarket", sport=code, espn_event_id="12", event_id="137", event_slug="fixture-12", market_id="540"
    )
    raw = {
        "id": "12",
        "date": START,
        "competitions": [
            {
                "date": START,
                "status": {"type": {"name": "STATUS_SCHEDULED"}},
                "competitors": [
                    {"homeAway": side, "team": {"id": str(i), "displayName": side.title(), "name": side.title()}}
                    for i, side in enumerate(("away", "home"), 1)
                ],
            }
        ],
    }
    event = import_module(f"sports_skills.{code}._connector")._normalize_event(raw)
    board = {"status": True, "data": {"events": [event]}}
    result = market_event(comparison, board, observed_at=OBSERVED)
    assert result["data"]["sport_key"] == MODULES[code]


@pytest.mark.parametrize("problem", ["league", "provider", "id", "missing", "duplicate", "contract", "status"])
def test_wrong_or_incomplete_capture(problem):
    comparison, board = capture("pga")
    event = board["events"][0]
    if problem == "league":
        board["league"] = "lpga"
    elif problem == "provider":
        board["provider_namespace"] = "sports-skills/other"
    elif problem == "id":
        event["id"] = "13"
    elif problem == "missing":
        event["competitors"][1]["id"] = ""
    elif problem == "duplicate":
        event["competitors"][1]["id"] = "1"
    elif problem == "contract":
        comparison["data"]["source_market"]["market_id"] = ""
    else:
        event["status"] = "live"
    with pytest.raises(ValueError):
        market_event(comparison, board, observed_at=OBSERVED)


@pytest.mark.parametrize("code", ["mma", "f1", "xctf", "pga", "atp", "cricket"])
def test_sport_specific_entrant_fields(code):
    comparison, board = capture(code)
    event = board["events"][0]
    people = event.pop("competitors")
    if code == "mma":
        event["fighters"] = [{"fighter_id": p["id"], "fighter": p["name"]} for p in people]
    elif code == "xctf":
        event["competitors"] = [{"athlete_id": p["id"], "name": p["name"]} for p in people]
    elif code == "f1":
        event["competitors"] = [{"driver_id": p["id"], "full_name": p["name"]} for p in people]
    elif code == "pga":
        event["leaderboard"] = people
        event["start_date"] = event.pop("start_time")
    elif code == "atp":
        event["competitors"] = [{"athlete": {"id": p["id"], "displayName": p["name"]}} for p in people]
    else:
        event["event_id"] = event.pop("id")
        event["date"] = event.pop("start_time")
        event["competitors"] = [
            {"team_id": p["team"]["id"], "team": p["team"]["name"], "home_away": p["home_away"]} for p in people
        ]
    view = market_event(comparison, board, observed_at=OBSERVED)["data"]["machina_sports_schema"]["event_view"]
    assert len(view["participants" if code == "cricket" else "players"]) == len(people)


def test_golf_reference_matches_offline_converter():
    import json
    from pathlib import Path

    path = Path(__file__).parent / "fixtures" / "golf-market.json"
    assert market_event(*capture("pga"), observed_at=OBSERVED) == json.loads(path.read_text(encoding="utf-8"))


def test_registry_accounts_for_every_sdk_module():
    from sports_skills.cli import _REGISTRY

    non_sports = {
        "betting",
        "gemini",
        "images",
        "kalshi",
        "markets",
        "metadata",
        "news",
        "novig",
        "polymarket",
        "polymarket-trading",
        "prophetx",
    }
    assert set(_REGISTRY) - non_sports == set(MODULES)


@pytest.mark.parametrize("league", sorted(LEAGUES))
def test_sdk_soccer_schedule_requires_correct_competition(league):
    from sports_skills.football._connector import _normalize_espn_event

    comparison, _ = capture(league)
    data = comparison["data"]
    data["sport"] = "football"
    data["source_market"] = dict(
        venue="polymarket",
        sport="football",
        espn_event_id="12",
        event_id="137",
        event_slug="fixture-12",
        market_id="540",
    )
    raw = {
        "id": "12",
        "date": START,
        "competitions": [
            {
                "date": START,
                "status": {"type": {"name": "STATUS_SCHEDULED"}},
                "competitors": [
                    {"homeAway": side, "team": {"id": str(i), "displayName": side.title()}}
                    for i, side in enumerate(("away", "home"), 1)
                ],
            }
        ],
    }
    event = _normalize_espn_event(raw, league)
    board = {"status": True, "data": {"events": [event]}}
    result = market_event(comparison, board, observed_at=OBSERVED)
    assert result["data"]["league"] == league
    event["competition"]["id"] = "another-competition"
    with pytest.raises(ValueError, match="competition"):
        market_event(comparison, board, observed_at=OBSERVED)
