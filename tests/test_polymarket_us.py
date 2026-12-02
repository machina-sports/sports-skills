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
            "marketSides": [
                {"description": "Lakers", "long": True, "price": "0.7400", "team": {"name": "Los Angeles Lakers"}},
                {"description": "Pelicans", "long": False, "price": "0.7500", "team": {"name": "New Orleans Pelicans"}},
            ],
            "bestBidQuote": {"value": "0.7400", "currency": "USD"},
            "bestAskQuote": {"value": "0.7500", "currency": "USD"},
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
    inner.assert_called_once_with({"params": {"event_slug": "x", "live_prices": False}})
    assert "resolve_us_market" in cli._REGISTRY["polymarket"]
    assert "live_prices" in cli._REGISTRY["polymarket"]["resolve_us_market"]["optional"]
    assert "live_prices" in cli._BOOL_PARAMS


BBO = {
    "marketData": {
        "marketSlug": "aec-nba-lal-no-2026-12-02",
        "bestBid": {"value": "0.7700", "currency": "USD"},
        "bestAsk": {"value": "0.7900", "currency": "USD"},
        "lastTradePx": {"value": "0.7800", "currency": "USD"},
        "bidShares": "510000",
        "askShares": "540000",
        "sharesTraded": "137986.83",
        "openInterest": "121920.76",
        "state": "MARKET_STATE_OPEN",
        "lastPriceSample": {"ts": "2026-12-02T21:53:31Z"},
    }
}


def _us_with_bbo(bbo):
    events = _us_by(game=[US_EVENT])
    seen = []

    def fake(endpoint, params=None, ttl=60):
        if endpoint.endswith("/bbo"):
            seen.append((endpoint, ttl))
            return bbo
        return events(endpoint, params, ttl)

    return fake, seen


def test_catalog_prices_per_side_short_is_mirror_of_long_book():
    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), _us_by(game=[US_EVENT]))
    [market] = result["data"]["us_event"]["moneyline_markets"]
    assert market["price_source"] == "catalog"
    assert "live" not in market
    long_side, short_side = market["sides"]
    assert long_side == {
        "name": "Lakers",
        "team": "Los Angeles Lakers",
        "side": "long",
        "bid": 0.74,
        "ask": 0.75,
        "mid": 0.745,
        "implied_probability": 0.745,
    }
    # Not the raw outcomePrices (0.74 / 0.75): the short side mirrors the book.
    assert short_side["name"] == "Pelicans"
    assert (short_side["bid"], short_side["ask"], short_side["mid"]) == (0.25, 0.26, 0.255)


def test_live_prices_reads_bbo():
    us, seen = _us_with_bbo(BBO)
    result = _run({"event_slug": GLOBAL_EVENT["slug"], "live_prices": True}, _gamma_event(GLOBAL_EVENT), us)
    [market] = result["data"]["us_event"]["moneyline_markets"]
    assert seen == [("/v1/markets/aec-nba-lal-no-2026-12-02/bbo", 5)]
    assert market["price_source"] == "live_bbo"
    long_side, short_side = market["sides"]
    assert (long_side["bid"], long_side["ask"], long_side["mid"]) == (0.77, 0.79, 0.78)
    assert (short_side["bid"], short_side["ask"], short_side["mid"]) == (0.21, 0.23, 0.22)
    assert market["live"]["last_trade_price"] == 0.78
    assert market["live"]["bid_shares"] == 510000.0
    assert market["live"]["state"] == "MARKET_STATE_OPEN"


def test_live_prices_not_requested_skips_bbo():
    us, seen = _us_with_bbo(BBO)
    _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), us)
    assert seen == []


def test_live_bbo_failure_keeps_catalog_prices():
    us, _ = _us_with_bbo({"error": True, "message": "Service Unavailable"})
    result = _run({"event_slug": GLOBAL_EVENT["slug"], "live_prices": True}, _gamma_event(GLOBAL_EVENT), us)
    assert result["status"] is True
    [market] = result["data"]["us_event"]["moneyline_markets"]
    assert market["price_source"] == "catalog"
    assert market["price_error"] == "Service Unavailable"
    assert market["sides"][0]["mid"] == 0.745


def test_missing_quotes_and_sides_fall_back_to_outcomes():
    bare = dict(US_EVENT["markets"][0])
    for key in ("marketSides", "bestBidQuote", "bestAskQuote"):
        bare.pop(key)
    event = dict(US_EVENT, markets=[bare])
    result = _run({"event_slug": GLOBAL_EVENT["slug"]}, _gamma_event(GLOBAL_EVENT), _us_by(game=[event]))
    [market] = result["data"]["us_event"]["moneyline_markets"]
    assert market["outcomes"] == ["Lakers", "Pelicans"]
    assert [s["side"] for s in market["sides"]] == ["long", "short"]
    assert all(s["bid"] is None and s["ask"] is None and s["mid"] is None for s in market["sides"])
