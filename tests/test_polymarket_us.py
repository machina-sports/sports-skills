"""Unit tests for polymarket.resolve_us_market (no network)."""

from unittest.mock import patch

from sports_skills import cli, polymarket
from sports_skills.polymarket import _connector as poly_connector

GLOBAL_EVENT = {
    "id": "1414570",
    "slug": "nba-lal-nop-2026-12-02",
    "title": "Lakers vs. Pelicans",
    "gameId": 20024209,
    "startTime": "2026-12-03T01:00:00Z",
    "active": True,
    "closed": False,
}

US_EVENT = {
    "id": "20001",
    "slug": "nba-lal-no-2026-12-02",
    "title": "LA Lakers vs. NO Pelicans",
    "gameId": 20024209,
    "startTime": "2026-12-03T01:00:00Z",
    "active": True,
    "closed": False,
    "markets": [
        {
            "id": "2663660",
            "slug": "aec-nba-lal-no-2026-12-02",
            "question": "Who will win?",
            "marketType": "moneyline",
            "sportsMarketType": "basketball_team_full_game_winner",
            "outcomes": '["Lakers","Pelicans"]',
            "outcomePrices": '["0.7400","0.7500"]',
            "active": True,
            "closed": False,
        },
        {"id": "1", "slug": "tsc-total", "marketType": "totals", "active": True},
    ],
}


def _run(params, gamma, us):
    with (
        patch.object(poly_connector, "_gamma_request", side_effect=gamma),
        patch.object(poly_connector, "_us_request", side_effect=us),
    ):
        return poly_connector.resolve_us_market({"params": params})


def _gamma_event(event):
    def fake(endpoint, params=None, ttl=120):
        assert endpoint == "/events"
        return [event] if params.get("slug") == event["slug"] else []

    return fake


def _us_by(game=None, slug=None):
    def fake(endpoint, params=None, ttl=60):
        assert endpoint == "/v1/events"
        if "gameId" in params:
            return {"events": game or []}
        return {"events": slug or []}

    return fake


def test_matches_by_game_id_when_slugs_differ():
    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), _us_by(game=[US_EVENT]))
    data = result["data"]
    assert result["status"] is True
    assert data["matched"] is True
    assert data["match_method"] == "game_id"
    assert data["us_event"]["url"] == "https://polymarket.us/event/nba-lal-no-2026-12-02"
    assert data["global_event"]["url"] == "https://polymarket.com/event/nba-lal-nop-2026-12-02"
    [market] = data["us_event"]["moneyline_markets"]
    assert market["slug"] == "aec-nba-lal-no-2026-12-02"
    assert market["outcomes"] == ["Lakers", "Pelicans"]


def test_falls_back_to_slug_when_no_game_id():
    event = dict(GLOBAL_EVENT, gameId=None, slug="nba-champ-2027")
    us_event = dict(US_EVENT, gameId=None, slug="nba-champ-2027", startTime="")
    result = _run({"event_slug": event["slug"]}, _gamma_event(event), _us_by(slug=[us_event]))
    assert result["data"]["matched"] is True
    assert result["data"]["match_method"] == "slug"


def test_slug_with_different_game_is_not_a_match():
    event = dict(GLOBAL_EVENT, slug="nba-lal-no-2026-12-02")
    us_event = dict(US_EVENT, gameId=99999)
    result = _run({"event_slug": event["slug"]}, _gamma_event(event), _us_by(game=[], slug=[us_event]))
    assert result["status"] is True
    assert result["data"]["matched"] is False
    assert result["data"]["us_event"] is None
    assert "different game" in result["data"]["reason"]


def test_slug_with_far_kickoff_is_not_a_match():
    event = dict(GLOBAL_EVENT, gameId=None, slug="nba-lal-no-2026-12-02")
    us_event = dict(US_EVENT, gameId=None, startTime="2026-12-05T01:00:00Z")
    result = _run({"event_slug": event["slug"]}, _gamma_event(event), _us_by(slug=[us_event]))
    assert result["data"]["matched"] is False
    assert "kickoff" in result["data"]["reason"]


def test_ambiguous_game_id_prefers_exact_slug_else_no_match():
    other = dict(US_EVENT, id="20002", slug="nba-lal-no-2026-12-02-props")
    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), _us_by(game=[US_EVENT, other]))
    assert result["data"]["matched"] is False
    assert "Ambiguous" in result["data"]["reason"]

    exact = dict(US_EVENT, slug=GLOBAL_EVENT["slug"])
    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), _us_by(game=[exact, other]))
    assert result["data"]["matched"] is True
    assert result["data"]["us_event"]["slug"] == GLOBAL_EVENT["slug"]


def test_no_us_event_is_no_match():
    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), _us_by())
    assert result["status"] is True
    assert result["data"]["matched"] is False
    assert result["data"]["match_method"] is None


def test_us_outage_is_an_error_not_a_no_match():
    def down(endpoint, params=None, ttl=60):
        return {"error": True, "status_code": 503, "message": "Service Unavailable"}

    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), down)
    assert result["status"] is False
    assert result["message"] == "API error (503): Service Unavailable"


def test_market_slug_resolves_parent_event():
    calls = []

    def gamma(endpoint, params=None, ttl=120):
        calls.append((endpoint, params))
        if endpoint == "/markets":
            return [{"slug": "nba-lal-nop-2026-12-02-total-220pt5", "events": [{"slug": GLOBAL_EVENT["slug"]}]}]
        return [GLOBAL_EVENT]

    result = _run({"market_slug": "nba-lal-nop-2026-12-02-total-220pt5"}, gamma, _us_by(game=[US_EVENT]))
    assert result["data"]["matched"] is True
    assert calls[0] == ("/markets", {"slug": "nba-lal-nop-2026-12-02-total-220pt5"})


def test_requires_an_identifier():
    result = poly_connector.resolve_us_market({"params": {}})
    assert result["status"] is False
    assert "required" in result["message"]


def test_global_event_not_found():
    result = _run({"event_slug": "missing"}, _gamma_event(GLOBAL_EVENT), _us_by())
    assert result["status"] is False
    assert "not found" in result["message"]


def test_public_wrapper_and_cli_registry():
    with patch("sports_skills.polymarket._resolve_us_market", return_value={"status": True}) as inner:
        polymarket.resolve_us_market(event_slug="x")
    inner.assert_called_once_with({"params": {"event_slug": "x"}})
    assert "resolve_us_market" in cli._REGISTRY["polymarket"]
