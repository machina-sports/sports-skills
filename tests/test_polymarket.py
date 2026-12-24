"""Unit tests for the polymarket module (no network)."""

import gzip
import inspect
import io
import json
import math
import re
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from sports_skills import cli, polymarket
from sports_skills.polymarket import _connector as poly_connector
from sports_skills.polymarket._connector import (
    _normalize_market,
    _text_match,
    _text_match_market,
)


def test_league_search_provider_error_is_returned_without_fallback():
    calls = []

    def fake_gamma(endpoint, params=None, ttl=120):
        calls.append(endpoint)
        return {"error": True, "status_code": 503, "message": "Service Unavailable"}

    with (
        patch.object(poly_connector, "_get_sports_config", return_value={"nfl": {"series": "10187"}}),
        patch.object(poly_connector, "_gamma_request", side_effect=fake_gamma),
    ):
        result = poly_connector.search_markets({"params": {"sport": "nfl", "query": "49ers"}})

    assert result["status"] is False
    assert result["message"] == "API error (503): Service Unavailable"
    assert calls == ["/events"]


class TestTextMatch:
    """Cross-venue callers (markets.compare_odds) build "<away> <home>"
    queries whose tokens are never contiguous in Polymarket titles."""

    def test_normalize_market_tolerates_null_tags(self):
        market = _normalize_market(
            {
                "id": "m1",
                "question": "Will the Orioles beat the Rays?",
                "tags": None,
                "events": None,
            }
        )
        assert market["tags"] == []
        assert market["event_id"] == ""

    def test_contiguous_match_still_works(self):
        event = {"title": "Baltimore Orioles vs. Tampa Bay Rays", "description": "", "slug": ""}
        assert _text_match("Tampa Bay Rays", event) is True

    def test_two_token_query_matches_non_contiguous_title(self):
        event = {"title": "Baltimore Orioles vs. Tampa Bay Rays", "description": "", "slug": ""}
        assert _text_match("Orioles Rays", event) is True

    def test_two_token_query_requires_all_tokens(self):
        event = {"title": "Baltimore Orioles vs. Tampa Bay Rays", "description": "", "slug": ""}
        assert _text_match("Orioles Yankees", event) is False

    def test_tokens_must_match_one_semantic_field(self):
        event = {"title": "Orioles moneyline", "description": "Rays futures", "slug": "mlb"}
        assert _text_match("Orioles Rays", event) is False

    def test_token_matching_uses_word_boundaries(self):
        event = {"title": "Programs featuring Eagles", "description": "", "slug": ""}
        assert _text_match("Rams Eagles", event) is False

    def test_null_provider_fields_are_tolerated(self):
        event = {"title": "Baltimore Orioles vs. Tampa Bay Rays", "description": None, "slug": None}
        assert _text_match("Orioles Rays", event) is True

    def test_single_token_stays_contiguous_only(self):
        event = {"title": "Baltimore Orioles vs. Tampa Bay Rays", "description": "", "slug": ""}
        assert _text_match("Cardinals", event) is False


class TestTextMatchMarket:
    def test_two_token_query_matches_market_question(self):
        market = {"question": "Will the Orioles beat the Rays?", "slug": "", "events": []}
        assert _text_match_market("Orioles Rays", market) is True

    def test_two_token_query_matches_parent_event_title(self):
        market = {
            "question": "Moneyline",
            "slug": "",
            "events": [{"title": "Baltimore Orioles vs. Tampa Bay Rays", "slug": ""}],
        }
        assert _text_match_market("Orioles Rays", market) is True

    def test_tokens_must_not_span_multiple_parent_events(self):
        market = {
            "question": "Moneyline",
            "slug": "",
            "events": [
                {"title": "Baltimore Orioles", "slug": "orioles"},
                {"title": "Tampa Bay Rays", "slug": "rays"},
            ],
        }
        assert _text_match_market("Orioles Rays", market) is False

    def test_null_events_are_tolerated(self):
        market = {"question": "Will the Orioles beat the Rays?", "slug": None, "events": None}
        assert _text_match_market("Orioles Rays", market) is True

    def test_no_match_returns_false(self):
        market = {"question": "Moneyline", "slug": "", "events": [{"title": "Cubs vs. Cards", "slug": ""}]}
        assert _text_match_market("Orioles Rays", market) is False


class TestSearchMarketsApostrophes:
    """#162: Polymarket titles use a curly apostrophe ("2026 Men’s US Open
    Winner (Tennis)") and slugs drop it ("2026-mens-us-open-winner-tennis"),
    so a straight-apostrophe query found nothing."""

    @staticmethod
    def _search(monkeypatch, query):
        from sports_skills.polymarket import _connector

        event = json.loads((Path(__file__).parent / "fixtures" / "polymarket_us_open_event.json").read_text())
        # The captured fixture's markets have since closed; these tests pin
        # text matching on live markets, so mark them open explicitly.
        for market in event["markets"]:
            market["closed"] = False
        monkeypatch.setattr(
            _connector,
            "_gamma_request",
            lambda endpoint, params=None, ttl=120: [event] if endpoint == "/events" else [],
        )
        return _connector.search_markets({"params": {"query": query}})

    def test_possessive_query_matches_curly_apostrophe_title(self, monkeypatch):
        assert self._search(monkeypatch, "2026 Men's US Open")["data"]["count"] == 2

    def test_query_without_apostrophe_matches(self, monkeypatch):
        assert self._search(monkeypatch, "Mens US Open")["data"]["count"] == 2

    def test_plain_query_still_matches(self, monkeypatch):
        assert self._search(monkeypatch, "US Open")["data"]["count"] == 2

    def test_other_draw_does_not_match(self, monkeypatch):
        assert self._search(monkeypatch, "2026 Women's US Open")["data"]["count"] == 0


def _gm(market_id, active=True, closed=False, question="Seahawks vs. 49ers"):
    """Raw Gamma market; ``None`` drops the flag entirely."""
    market = {"id": market_id, "question": question, "slug": f"m-{market_id}", "outcomes": '["A", "B"]'}
    if active is not None:
        market["active"] = active
    if closed is not None:
        market["closed"] = closed
    return market


class TestSearchMarketsOpenOnly:
    """An active event does not make its nested markets active: every search
    branch yields only markets whose own flags are active=True, closed!=True."""

    @staticmethod
    def _search(monkeypatch, responses, config=None, **params):
        from sports_skills.polymarket import _connector

        calls = []

        def fake_gamma(endpoint, params=None, ttl=120):
            calls.append((endpoint, dict(params or {})))
            return responses.get(endpoint, [])

        monkeypatch.setattr(_connector, "_gamma_request", fake_gamma)
        monkeypatch.setattr(_connector, "_get_sports_config", lambda: config or {})
        result = _connector.search_markets({"params": params})
        return result, calls

    MIXED = [
        _gm("open"),
        _gm("closed", closed=True),
        _gm("inactive", active=False),
        _gm("no-flags", active=None, closed=None),
        _gm("string-flags", active="true", closed="false"),
    ]

    def _ids(self, result):
        return [m["id"] for m in result["data"]["markets"]]

    def test_series_branch_excludes_closed_children(self, monkeypatch):
        events = [{"id": "e1", "title": "Seahawks vs. 49ers", "active": True, "closed": False, "markets": self.MIXED}]
        result, _ = self._search(monkeypatch, {"/events": events}, config={"nfl": {"series": "10187"}}, sport="nfl")
        assert self._ids(result) == ["open"]

    def test_direct_markets_branch_excludes_closed_payloads(self, monkeypatch):
        result, _ = self._search(monkeypatch, {"/markets": self.MIXED})
        assert self._ids(result) == ["open"]

    def test_query_events_branch_excludes_closed_children(self, monkeypatch):
        events = [{"id": "e1", "title": "Seahawks vs. 49ers", "active": True, "closed": False, "markets": self.MIXED}]
        result, _ = self._search(monkeypatch, {"/events": events}, query="Seahawks")
        assert self._ids(result) == ["open"]

    def test_series_branch_deduplicates_before_limit(self, monkeypatch):
        events = [
            {"id": "e1", "title": "a", "markets": [_gm("A"), _gm("A")]},
            {"id": "e2", "title": "b", "markets": [_gm("A"), _gm("B")]},
        ]
        result, _ = self._search(
            monkeypatch, {"/events": events}, config={"nfl": {"series": "10187"}}, sport="nfl", limit=2
        )
        assert self._ids(result) == ["A", "B"]

    def test_league_search_never_falls_back_to_unscoped_markets(self, monkeypatch):
        responses = {"/events": [], "/markets": [_gm("other-sport")]}
        result, calls = self._search(monkeypatch, responses, config={"nfl": {"series": "10187"}}, sport="nfl")
        assert result["status"] is True
        assert self._ids(result) == []
        assert [endpoint for endpoint, _ in calls] == ["/events"]

    def test_unresolvable_sport_fails_instead_of_returning_every_sport(self, monkeypatch):
        responses = {"/events": [], "/markets": [_gm("other-sport")]}
        result, calls = self._search(monkeypatch, responses, config={}, sport="nfl")
        assert result["status"] is False
        assert "nfl" in result["message"]
        assert calls == []

    def test_event_details_keep_closed_markets_for_history(self, monkeypatch):
        from sports_skills.polymarket import _connector

        event = {"id": "e1", "slug": "s", "title": "t", "markets": [_gm("open"), _gm("closed", closed=True)]}
        monkeypatch.setattr(_connector, "_gamma_request", lambda endpoint, params=None, ttl=120: [event])
        result = _connector.get_event_details({"params": {"slug": "s"}})
        assert [m["status"] for m in result["data"]["markets"]] == ["active", "closed"]


# ============================================================
# get_todays_events: date-scoped, one bounded page, tradable markets
# ============================================================

# Field names/formats follow a public Gamma event: startDate is the listing
# time, startTime the game kickoff, endDate the game day; nested markets carry
# gameStartTime ("YYYY-MM-DD HH:MM:SS+00"). All IDs and values are synthetic.
_LISTING = "2026-10-23T00:51:16Z"
_CONFIG = {"nba": {"series": "S-NBA"}, "wnba": {"series": "S-WNBA"}}


def _mm(market_id, smt="moneyline", accepting=True, order_book=True, game_start=None, **flags):
    """Raw Gamma nested market; ``None`` drops an order flag entirely."""
    market = {
        "id": market_id,
        "question": f"Synthetic Owls vs. Synthetic Foxes ({market_id})",
        "slug": f"syn-{market_id}",
        "description": "Long resolution rules. " * 50,
        "outcomes": '["Owls", "Foxes"]',
        "outcomePrices": '["0.55", "0.45"]',
        "clobTokenIds": f'["{market_id}-tok-a", "{market_id}-tok-b"]',
        "active": True,
        "closed": False,
        "sportsMarketType": smt,
    }
    if accepting is not None:
        market["acceptingOrders"] = accepting
    if order_book is not None:
        market["enableOrderBook"] = order_book
    if game_start is not None:
        market["gameStartTime"] = game_start
    market.update(flags)
    return market


def _ge(event_id, start_time=None, markets=None, start_date=_LISTING, end_date=None, **extra):
    """Raw Gamma event; ``start_time`` is the kickoff, ``start_date`` the listing time."""
    event = {
        "id": event_id,
        "title": f"Synthetic event {event_id}",
        "slug": f"syn-{event_id}",
        "description": "Long event description. " * 50,
        "active": True,
        "closed": False,
        "startDate": start_date,
        "endDate": end_date or start_time or start_date,
        "markets": [_mm(f"{event_id}-ml")] if markets is None else markets,
    }
    if start_time is not None:
        event["startTime"] = start_time
    event.update(extra)
    return event


def _today(monkeypatch, response, **params):
    calls = []

    def fake_gamma(endpoint, params=None, ttl=120):
        calls.append((endpoint, dict(params or {})))
        return response

    monkeypatch.setattr(poly_connector, "_gamma_request", fake_gamma)
    monkeypatch.setattr(poly_connector, "_get_sports_config", lambda: _CONFIG)
    result = poly_connector.get_todays_events({"params": {"sport": "nba", **params}})
    return result, calls


_DATED_PAGE = [
    # 00:00Z on the 30th is still the 29th in New York (EDT, UTC-4).
    _ge("late", "2026-10-30T00:00:00Z", [_mm("late-ml", game_start="2026-10-30 00:00:00+00")], eventDate="2026-10-29"),
    # Listed on the 29th, but the game is days later.
    _ge("next", "2026-11-02T00:00:00Z", start_date="2026-10-29T12:00:00Z"),
    _ge("old", "2026-10-28T18:00:00Z"),
    # Kickoff only on the nested market.
    _ge("mkt-only", None, [_mm("mkt-only-ml", game_start="2026-10-29 18:00:00+00")]),
    # No kickoff anywhere: listing/end/eventDate all say the 29th but are not a game time.
    _ge("undated", None, start_date="2026-10-29T10:00:00Z", end_date="2026-10-29T23:00:00Z", eventDate="2026-10-29"),
]


@pytest.mark.parametrize(
    "date,tz,expected",
    [
        ("2026-10-29", "America/New_York", ["late", "mkt-only"]),
        ("2026-10-29", "UTC", ["mkt-only"]),
        ("2026-10-30", "UTC", ["late"]),
    ],
)
def test_todays_events_scope_kickoff_to_local_date(monkeypatch, date, tz, expected):
    result, calls = _today(monkeypatch, _DATED_PAGE, date=date, timezone=tz)
    assert result["status"] is True
    data = result["data"]
    assert [e["id"] for e in data["events"]] == expected
    assert data["count"] == len(expected)
    assert (data["date"], data["timezone"]) == (date, tz)
    # Unknown kickoff is reported, never guessed from listing/end dates.
    assert data["unknown_start"] == ["undated"]
    assert data["complete"] is False
    assert data["scanned"] == len(_DATED_PAGE)
    assert len(calls) == 1


def test_todays_events_expose_authoritative_game_start(monkeypatch):
    result, _ = _today(monkeypatch, _DATED_PAGE, date="2026-10-30", timezone="UTC")
    event = result["data"]["events"][0]
    assert event["game_start_time"] == "2026-10-30T00:00:00Z"
    assert event["start_date"] == _LISTING
    assert event["markets"][0]["game_start_time"] == "2026-10-30 00:00:00+00"


def test_todays_events_default_to_today_in_utc(monkeypatch):
    result, _ = _today(monkeypatch, [])
    assert result["status"] is True
    assert result["data"]["timezone"] == "UTC"
    assert result["data"]["date"] == datetime.now(timezone.utc).date().isoformat()


@pytest.mark.parametrize("params", [{"date": "2026-13-01"}, {"date": "tomorrow"}, {"timezone": "Mars/Base"}])
def test_todays_events_reject_invalid_date_or_timezone(monkeypatch, params):
    result, calls = _today(monkeypatch, [], **params)
    assert result["status"] is False
    assert calls == []


@pytest.mark.parametrize(
    "page,offset,expected",
    [
        # Full page filtered to nothing: more may follow, so not exhaustive.
        ([_ge("a", "2026-11-05T00:00:00Z"), _ge("b", "2026-11-06T00:00:00Z")], 0, (2, True, False)),
        ([_ge("a", "2026-11-05T00:00:00Z"), _ge("b", "2026-11-06T00:00:00Z")], 4, (6, True, False)),
        # Short page after skipped rows: earlier pages were not scanned here.
        ([_ge("a", "2026-11-05T00:00:00Z")], 4, (None, False, False)),
        # Short first page, every kickoff known: a real exhaustive empty.
        ([_ge("a", "2026-11-05T00:00:00Z")], 0, (None, False, True)),
        ([], 0, (None, False, True)),
    ],
)
def test_todays_events_scan_one_bounded_page(monkeypatch, page, offset, expected):
    result, calls = _today(monkeypatch, page, date="2026-10-29", limit=2, offset=offset)
    assert result["status"] is True
    data = result["data"]
    assert data["events"] == []
    assert (data["next_offset"], data["truncated"], data["complete"]) == expected
    assert data["scanned"] == len(page)
    assert data["offset"] == offset
    assert len(calls) == 1
    assert calls[0][1]["limit"] == 2
    assert calls[0][1].get("offset", 0) == offset


@pytest.mark.parametrize(
    "response",
    [
        {"error": True, "status_code": 503, "message": "Service Unavailable"},
        {"unexpected": "shape"},
        {"events": "nope"},
        None,
        "not-json-collection",
        ["not-an-event"],
    ],
)
def test_todays_events_failures_are_not_empty_success(monkeypatch, response):
    result, calls = _today(monkeypatch, response, date="2026-10-29")
    assert result["status"] is False
    assert result["data"] is None
    assert len(calls) == 1


_MIXED_MARKETS = [
    _mm("ml-open", game_start="2026-10-30 00:00:00+00"),
    _mm("ml-closed", closed=True),
    _mm("ml-inactive", active=False),
    _mm("ml-not-accepting", accepting=False),
    _mm("spread-open", smt="spreads"),
    _mm("ml-no-order-flags", accepting=None, order_book=None),
]


def _mixed(monkeypatch, **params):
    page = [_ge("game", "2026-10-30T00:00:00Z", _MIXED_MARKETS)]
    result, _ = _today(monkeypatch, page, date="2026-10-29", timezone="America/New_York", **params)
    assert result["status"] is True
    (event,) = result["data"]["events"]
    return event


def test_todays_events_exclude_known_unavailable_markets(monkeypatch):
    event = _mixed(monkeypatch)
    markets = {m["id"]: m for m in event["markets"]}
    assert list(markets) == ["ml-open", "spread-open", "ml-no-order-flags"]
    # Full read by default: compact is opt-in.
    assert "description" in event and "description" in markets["ml-open"]
    assert markets["ml-open"]["accepting_orders"] is True
    assert markets["ml-open"]["enable_order_book"] is True
    # Missing provider flags stay unknown, never fabricated as tradable.
    assert markets["ml-no-order-flags"].get("accepting_orders") is None
    assert markets["ml-no-order-flags"].get("enable_order_book") is None


def test_todays_events_compact_moneyline_summary(monkeypatch):
    event = _mixed(monkeypatch, sports_market_types="moneyline", compact=True)
    assert event["id"] == "game"
    assert "description" not in event
    assert [m["id"] for m in event["markets"]] == ["ml-open", "ml-no-order-flags"]
    market = event["markets"][0]
    assert "description" not in market
    assert market["question"] == "Synthetic Owls vs. Synthetic Foxes (ml-open)"
    assert market["slug"] == "syn-ml-open"
    assert [o["clob_token_id"] for o in market["outcomes"]] == ["ml-open-tok-a", "ml-open-tok-b"]
    assert [o["name"] for o in market["outcomes"]] == ["Owls", "Foxes"]
    assert market["game_start_time"] == "2026-10-30 00:00:00+00"
    assert market["status"] == "active"
    assert (market["accepting_orders"], market["enable_order_book"]) == (True, True)
    assert event["markets"][1].get("accepting_orders") is None


# ============================================================
# Broad listings keep future fixtures (markets/_connector, markets/_ucl)
# ============================================================


def _broad(monkeypatch, **params):
    calls = []

    def fake_gamma(endpoint, params=None, ttl=120):
        calls.append((endpoint, dict(params or {})))
        return [_ge("future", "2027-03-01T00:00:00Z", [_mm("future-ml"), _mm("future-closed", closed=True)])]

    monkeypatch.setattr(poly_connector, "_gamma_request", fake_gamma)
    monkeypatch.setattr(poly_connector, "_get_sports_config", lambda: _CONFIG)
    return poly_connector.get_sports_events({"params": params}), calls


def test_sports_events_sport_routes_to_exact_series_without_date_filter(monkeypatch):
    result, calls = _broad(monkeypatch, sport="NBA", limit=100, offset=100)
    assert result["status"] is True
    assert [(endpoint, p.get("series_id")) for endpoint, p in calls] == [("/events", "S-NBA")]
    assert (calls[0][1]["limit"], calls[0][1]["offset"]) == (100, 100)
    (event,) = result["data"]["events"]
    assert event["id"] == "future"
    assert "description" in event
    assert [m["status"] for m in event["markets"]] == ["active", "closed"]


def test_sports_events_unknown_sport_fails_closed(monkeypatch):
    result, calls = _broad(monkeypatch, sport="quidditch")
    assert result["status"] is False
    assert "quidditch" in result["message"]
    assert calls == []


def test_public_surface_advertises_new_options():
    today = inspect.signature(polymarket.get_todays_events).parameters
    new = {"date", "timezone", "sports_market_types", "compact"}
    assert {"sport", "limit", "offset"} | new <= set(today)
    assert today["limit"].default == 30
    assert today["date"].default is None
    assert today["timezone"].default == "UTC"
    assert today["compact"].default is False
    assert "sport" in inspect.signature(polymarket.get_sports_events).parameters

    registry = cli._REGISTRY["polymarket"]
    assert {"limit", "offset"} | new <= set(registry["get_todays_events"].get("optional", []))
    assert "sport" in registry["get_sports_events"]["optional"]


@pytest.mark.parametrize("reader", ["get_todays_events", "get_sports_events"])
@pytest.mark.parametrize("response", [{"unexpected": "shape"}, [_ge("bad", "2026-10-29T12:00:00Z", markets={})], [_ge("bad", "2026-10-29T12:00:00Z", markets=False)]])
def test_event_readers_reject_malformed_even_empty_containers(monkeypatch, reader, response):
    monkeypatch.setattr(poly_connector, "_gamma_request", lambda *a, **k: response)
    monkeypatch.setattr(poly_connector, "_get_sports_config", lambda: _CONFIG)
    result = getattr(poly_connector, reader)({"params": {"sport": "nba", "date": "2026-10-29"}})
    assert result["status"] is False
    assert result["data"] is None


@pytest.mark.parametrize("missing", ["active", "closed", "acceptingOrders", "enableOrderBook"])
def test_unknown_market_state_cannot_prove_complete_availability(monkeypatch, missing):
    market = _mm("unknown-state")
    del market[missing]
    result, _ = _today(monkeypatch, [_ge("game", "2026-10-29T12:00:00Z", [market])], date="2026-10-29")
    assert result["status"] is True
    expected_status = "unknown" if missing in ("active", "closed") else "active"
    assert result["data"]["events"][0]["markets"][0]["status"] == expected_status
    assert result["data"]["complete"] is False
    assert result["data"]["unknown_market_state"] == ["unknown-state"]


@pytest.mark.parametrize("market_type", [["moneyline"], [], False, 0, {}])
def test_invalid_market_type_is_not_a_successful_empty_lookup(monkeypatch, market_type):
    result, calls = _today(monkeypatch, [], date="2026-10-29", sports_market_types=market_type)
    assert result["status"] is False
    assert calls == []



class _FakeResponse(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestLiveFetchGzip:
    """Gamma serves /events pages with limit above 50 gzip-only: without
    Accept-Encoding: gzip it answers 406 gzip_required."""

    def test_large_events_page_is_requested_and_read_compressed(self, monkeypatch):
        events = [{"id": "1", "title": "Knicks vs. Raptors"}]

        def fake_urlopen(req, timeout=None, context=None):
            if req.get_header("Accept-encoding") != "gzip":
                raise urllib.error.HTTPError(req.full_url, 406, "Not Acceptable", {}, io.BytesIO(b"gzip_required"))
            return _FakeResponse(gzip.compress(json.dumps(events).encode()), {"Content-Encoding": "gzip"})

        monkeypatch.setattr(poly_connector.urllib.request, "urlopen", fake_urlopen)

        raw, err = poly_connector._live_http_fetch(
            "https://gamma-api.polymarket.com/events?limit=100", poly_connector._gamma_rate_limiter
        )

        assert err is None
        assert json.loads(raw) == events

    def test_uncompressed_reply_is_read_as_is(self, monkeypatch):
        monkeypatch.setattr(poly_connector.urllib.request, "urlopen", lambda req, **_: _FakeResponse(b"[]"))

        raw, err = poly_connector._live_http_fetch(
            "https://gamma-api.polymarket.com/events?limit=10", poly_connector._gamma_rate_limiter
        )

        assert err is None
        assert raw == b"[]"


class TestPolymarketSignatureTypes:
    """Verify Polymarket SignatureTypeV2 integer codes and CLI coercion."""

    @pytest.fixture(autouse=True)
    def _reset_cli_state(self):
        from sports_skills.polymarket import _cli

        saved = dict(_cli._CONFIG)
        saved_client = _cli._client_instance
        _cli._CONFIG.clear()
        _cli._client_instance = None
        try:
            yield
        finally:
            _cli._CONFIG.clear()
            _cli._CONFIG.update(saved)
            _cli._client_instance = saved_client

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("eoa", 0),
            ("poly_proxy", 1),
            ("proxy", 1),
            ("POLY_PROXY", 1),
            ("poly_gnosis_safe", 2),
            ("gnosis-safe", 2),
            ("POLY_GNOSIS_SAFE", 2),
            ("poly_1271", 3),
            ("0", 0),
            ("1", 1),
            ("2", 2),
            ("3", 3),
            (0, 0),
            (1, 1),
            (2, 2),
            (3, 3),
        ],
    )
    def test_configure_resolves_signature_type_v2_codes(self, raw, expected):
        from sports_skills.polymarket import _cli

        res = _cli.configure(signature_type=raw)
        assert res["status"] is True
        assert _cli._CONFIG["signature_type"] == expected

    def test_cli_kwargs_digit_string_roundtrips_into_configure(self):
        from sports_skills.polymarket import _cli

        parsed = cli._parse_cli_kwargs(["--signature_type=1", "--funder=0x1111111111111111111111111111111111111111"])
        res = _cli.configure(**parsed)
        assert res["status"] is True
        assert _cli._CONFIG["signature_type"] == 1
        assert _cli._CONFIG["funder"] == "0x1111111111111111111111111111111111111111"

    @pytest.mark.parametrize("bad", ["ledger", "-1", "4", "99", -1, 4, 99, True, False])
    def test_configure_rejects_invalid_signature_type(self, bad):
        from sports_skills.polymarket import _cli

        res = _cli.configure(signature_type=bad)
        assert res["status"] is False
        assert "signature_type" in res["message"]
        assert "signature_type" not in _cli._CONFIG

    @pytest.mark.parametrize(("alias", "expected_code"), [("proxy", 1), ("gnosis-safe", 2)])
    def test_get_client_passes_resolved_signature_type_to_clob_client(self, monkeypatch, alias, expected_code):
        import sys
        import types

        from sports_skills.polymarket import _cli

        captured = {}

        class FakeClobClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def create_or_derive_api_key(self):
                return {"apiKey": "k"}

            def set_api_creds(self, creds):
                captured["creds"] = creds

        fake_mod = types.ModuleType("py_clob_client_v2")
        fake_mod.ClobClient = FakeClobClient
        monkeypatch.setitem(sys.modules, "py_clob_client_v2", fake_mod)
        monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "test-placeholder-key")

        assert _cli.configure(signature_type=alias, funder="0x2222222222222222222222222222222222222222")["status"] is True
        client = _cli._get_client()
        assert client is not None
        assert captured["signature_type"] == expected_code
        assert captured["funder"] == "0x2222222222222222222222222222222222222222"


_DOWN = {"error": True, "status_code": 503, "message": "HTTP 503"}


@pytest.fixture
def gamma(monkeypatch):
    """``gamma(answers)``: /sports, /markets and /events answer from ``answers`` (default: down), uncached."""
    monkeypatch.setattr(poly_connector, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(poly_connector, "_cache_set", lambda *a, **k: None)

    def install(answers):
        monkeypatch.setattr(poly_connector, "_gamma_request", lambda endpoint, params=None, ttl=120: answers.get(endpoint, _DOWN))

    return install


def test_unscoped_search_with_every_read_down_is_an_error(gamma):
    gamma({})
    result = polymarket.search_markets(query="Denver")
    assert result["status"] is False
    assert "503" in result["message"]


@pytest.mark.parametrize("down", ["/markets", "/events"])
def test_unscoped_search_with_one_read_down_keeps_the_other_and_says_so(gamma, down):
    event = {"id": "e1", "title": "Nuggets vs. Lakers", "markets": [_gm("from-events")]}
    answers = {
        "/markets": [dict(_gm("from-markets"), question="Denver Nuggets vs Lakers")],
        "/events": [event],
        "/public-search": {"pagination": {}},
    }
    del answers[down]
    gamma(answers)
    result = polymarket.search_markets(query="Nuggets")
    assert result["status"] is True
    assert [w["stage"] for w in result["data"]["warnings"]] == [down.strip("/")]
    assert "incomplete" in result["message"]


@pytest.mark.parametrize(
    "call",
    [
        lambda: polymarket.search_markets(sport="nfl", query="Seahawks"),
        lambda: polymarket.get_sports_events(sport="nfl"),
        lambda: polymarket.get_todays_events(sport="nfl"),
        lambda: polymarket.get_sports_config(),
    ],
)
def test_a_failed_sports_list_read_is_reported_as_itself(gamma, call):
    # /sports answered 503: the sport is not unknown, the list could not be read.
    gamma({})
    result = call()
    assert result["status"] is False
    assert "503" in result["message"]
    assert "Unknown sport" not in result["message"]
    assert "Could not resolve" not in result["message"]


def test_a_failed_sports_list_read_is_not_kept(gamma, monkeypatch):
    # The real in-process cache, emptied, with no cross-process store.
    monkeypatch.setattr(poly_connector, "_cache", {})
    monkeypatch.setattr(poly_connector, "_cache_get", lambda key, wait=False: (poly_connector._cache.get(key) or (None,))[0])
    monkeypatch.setattr(poly_connector, "_cache_set", lambda key, value, ttl=300: poly_connector._cache.__setitem__(key, (value,)))
    gamma({})
    assert poly_connector._get_sports_config() == {}
    gamma({"/sports": [{"sport": "nfl", "series": "10187"}]})
    assert poly_connector._get_sports_config()["nfl"]["series"] == "10187"


def test_batch_prices_name_the_tokens_whose_read_failed(monkeypatch):
    monkeypatch.setattr(
        poly_connector, "_clob_request", lambda endpoint, params=None, **kw: _DOWN if params["token_id"] == "b" else {"mid": "0.4"}
    )
    result = polymarket.get_market_prices(token_ids=["a", "b"])
    assert result["status"] is True
    assert [p["token_id"] for p in result["data"]["prices"]] == ["a"]
    assert [w["token_id"] for w in result["data"]["warnings"]] == ["b"]
    assert "incomplete" in result["message"]
    monkeypatch.setattr(poly_connector, "_clob_request", lambda endpoint, params=None, **kw: _DOWN)
    result = polymarket.get_market_prices(token_ids=["a", "b"])
    assert result["status"] is False
    assert "503" in result["message"]


@pytest.fixture
def fetched(monkeypatch):
    """``fetched(*replies)``: the HTTP layer answers each read with the next reply's bytes. Real cache, emptied."""
    monkeypatch.setattr(poly_connector, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    urls = []

    def install(*replies):
        queue = list(replies)
        monkeypatch.setattr(poly_connector, "_http_fetch", lambda url, limiter, body=None: urls.append(url) or (queue.pop(0), None))
        return urls

    return install


@pytest.mark.parametrize("reply", [b'{"error": true, "message": "maintenance"}', b'{"unexpected": true}'])
def test_a_sports_list_reply_of_another_shape_is_a_failed_read_and_is_not_kept(fetched, reply):
    fetched(reply, json.dumps([{"sport": "nfl", "series": "10187"}]).encode())
    first = polymarket.get_sports_config()
    assert first["status"] is False
    assert polymarket.get_sports_config()["status"] is True


@pytest.mark.parametrize(
    "reply",
    [b'{"unexpected": true}', b'{"mid": "0"}', b'{"mid": null}', b'{"mid": "1.5"}', b'{"error": true, "message": "maintenance"}'],
)
def test_a_midpoint_that_is_not_a_price_is_a_failed_read_never_zero(fetched, reply):
    fetched(reply, reply, reply)
    assert polymarket.get_market_prices(token_id="a")["status"] is False
    assert polymarket.get_market_prices(token_ids=["a", "b"])["status"] is False


@pytest.mark.parametrize("call", [lambda: polymarket.search_markets(query="Denver"), lambda: polymarket.get_todays_events(sport="nfl")])
def test_a_listing_reply_of_another_shape_is_a_failed_read(gamma, call):
    # A 200 of the wrong shape (schema drift, a maintenance document) is not "no markets".
    gamma({"/sports": [{"sport": "nfl", "series": "10187"}], "/markets": {"unexpected": True}, "/events": {"unexpected": True}})
    result = call()
    assert result["status"] is False
    assert "did not return a list" in result["message"]


def test_an_events_reply_of_another_shape_is_not_kept(fetched):
    urls = fetched(b'{"unexpected": true}', b"[]")
    assert poly_connector._gamma("/events", params={"limit": 1}).get("error") is True
    assert poly_connector._gamma("/events", params={"limit": 1}) == []
    assert len(urls) == 2


def test_every_read_the_connector_makes_states_its_shape():
    from sports_skills.markets import _connector as markets_connector

    source = inspect.getsource(poly_connector) + inspect.getsource(markets_connector)
    reads = set()
    for api, name in (("gamma", "_gamma"), ("clob", "_clob"), ("us", "_us"), ("data", "_data")):
        for endpoint in re.findall(rf"\b{name}\(\s*f?\"([^\"]+)\"", source):
            reads.add((api, re.sub(r"\{[^}]+\}", "x", endpoint)))
    assert len(reads) >= 15
    unknown = [r for r in reads if "No expected shape" in str(poly_connector._shape_error(*r, None))]
    assert unknown == []


@pytest.fixture
def claims(monkeypatch):
    """A shared cache in memory: the keys claimed and not yet kept or released, after each call."""
    store, held = {}, set()

    def get_or_wait(key, **kwargs):
        if key not in store:
            held.add(key)
        return store.get(key)

    def put(key, value, ttl):
        store[key] = value
        held.discard(key)

    monkeypatch.setattr(poly_connector._shared_cache, "get_or_wait", get_or_wait)
    monkeypatch.setattr(poly_connector._shared_cache, "get", store.get)
    monkeypatch.setattr(poly_connector._shared_cache, "put", put)
    monkeypatch.setattr(poly_connector._shared_cache, "release", held.discard)
    return held


@pytest.mark.parametrize("mid", ["true", "false", str(10**350), "1e400", "NaN", "-Infinity", '"0.5_0"', '"NaN"', '"Infinity"', "[]"])
def test_a_midpoint_that_is_not_a_plain_number_is_a_failed_read_and_frees_its_claim(fetched, claims, mid):
    fetched(b'{"mid": ' + mid.encode() + b"}", b'{"mid": "0.45"}', b'{"price": "0.46"}', b'{"price": "0.44"}')
    assert polymarket.get_market_prices(token_id="a")["status"] is False
    assert claims == set()
    assert polymarket.get_market_prices(token_id="a")["data"]["midpoint"] == 0.45


@pytest.mark.parametrize("value", [10**350, float("nan"), float("inf"), True, "1_0", None])
def test_a_value_that_is_not_a_finite_plain_number_is_no_number_and_never_raises(value):
    assert poly_connector._number(value) is None


def test_a_shape_check_that_raises_is_a_wrong_shape_not_an_exception(monkeypatch):
    def raising(_data):
        raise ValueError("odd reply")

    monkeypatch.setattr(poly_connector, "_SHAPES", [("clob", re.compile(r"/midpoint"), ("a price", raising))])
    assert poly_connector._shape_error("clob", "/midpoint", {"mid": "0.5"})["status_code"] == "unexpected reply"


def test_the_request_layer_returns_an_error_when_the_fetch_raises(monkeypatch, fetched, claims):
    fetched()

    def raising(url, limiter, body=None):
        raise RuntimeError("socket closed")

    monkeypatch.setattr(poly_connector, "_http_fetch", raising)
    result = poly_connector._clob_request("/midpoint", params={"token_id": "a"})
    assert result["error"] is True and "socket closed" in result["message"]
    assert claims == set()


def test_a_read_that_raises_is_a_failed_read_and_frees_its_claim(monkeypatch, fetched, claims):
    urls = fetched(b"[]")

    def raising(url, limiter, body=None):
        urls.append(url)
        raise RuntimeError("socket closed")

    monkeypatch.setattr(poly_connector, "_http_fetch", raising)
    result = polymarket.get_sports_events()
    assert result["status"] is False and "socket closed" in result["message"]
    assert claims == set()


@pytest.mark.parametrize(
    ("call", "bad", "good"),
    [
        (lambda: polymarket.get_sports_events(), [b"[null]"], [b"[]"]),
        (lambda: polymarket.get_sports_events(), [b'[{"unexpected": true}]'], [b"[]"]),
        (lambda: polymarket.get_sports_events(), [b'[{"id": "1", "markets": {}}]'], [b"[]"]),
        (lambda: polymarket.search_markets(query="Denver"), [b'[{"unexpected": true}]'] * 2, [b"[]"] * 2),
        (lambda: polymarket.get_order_book(token_id="a"), [b'{"code": 503, "message": "down"}'], [b'{"bids": [], "asks": []}']),
        (lambda: polymarket.get_order_book(token_id="a"), [b'{"bids": [{}], "asks": []}'], [b'{"bids": [], "asks": []}']),
        (lambda: polymarket.get_last_trade_price(token_id="a"), [b'{"price": "maintenance"}'], [b'{"price": "0.65"}']),
        (lambda: polymarket.get_sports_market_types(), [b'{"unexpected": true}'], [b'{"marketTypes": ["moneyline"]}']),
        (lambda: polymarket.get_market_details(market_id="123"), [b'{"message": "maintenance"}'], [b'{"id": "123", "question": "Q?"}']),
    ],
)
def test_a_reply_without_the_fields_its_caller_reads_is_a_failed_read_and_is_not_kept(fetched, claims, call, bad, good):
    fetched(*bad, *good)
    assert call()["status"] is False
    assert claims == set()
    assert poly_connector._cache == {}
    assert call()["status"] is True


@pytest.mark.parametrize(
    ("read", "bad", "good"),
    [
        (lambda: poly_connector._us_bbo("example"), b'{"marketData": []}', b'{"marketData": {"bid": ".5"}}'),
        (lambda: poly_connector._us_events({}), b'{"events": {}}', b'{"events": []}'),
        (lambda: poly_connector._data("/v2/trades"), b'{"data": false}', b'{"data": []}'),
        (lambda: poly_connector._us_events({}), b'{"events": [null]}', b'{"events": []}'),
        (lambda: poly_connector._data("/v2/trades"), b'{"data": ["trade"]}', b'{"data": []}'),
    ],
)
def test_a_us_or_trades_reply_of_another_shape_is_a_failed_read_and_is_not_kept(fetched, claims, read, bad, good):
    fetched(bad, good)
    first = read()
    assert "unexpected reply" in json.dumps(first)
    assert claims == set()
    assert poly_connector._cache == {}
    assert "unexpected reply" not in json.dumps(read())


@pytest.fixture
def shared_store(monkeypatch, tmp_path):
    """The real shared cache, on, in a private directory; the in-process cache emptied."""
    monkeypatch.setattr(poly_connector, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "on")
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE_WAIT", "0")
    return tmp_path


def _serve(monkeypatch, *replies):
    queue, urls = list(replies), []
    monkeypatch.setattr(poly_connector, "_http_fetch", lambda url, limiter, body=None: urls.append(url) or (queue.pop(0), None))
    return urls


def test_with_the_shared_store_on_a_wrong_shape_is_not_kept_and_the_next_call_reads_again(monkeypatch, shared_store):
    urls = _serve(monkeypatch, b'[{"unexpected": true}]', json.dumps([{"sport": "nfl", "series": "10187"}]).encode())
    assert polymarket.get_sports_config()["status"] is False
    assert not poly_connector._shared_cache.get('polymarket:gamma:/sports:{}')
    poly_connector._cache.clear()  # the next CLI call is a new process: only the shared store is left
    assert polymarket.get_sports_config()["status"] is True
    assert len(urls) == 2


def test_a_stale_cached_entry_of_another_shape_is_read_again_not_refused_forever(monkeypatch, shared_store):
    # Kept by an older version, or by another process: refreshed on the next read.
    poly_connector._shared_cache.put('polymarket:clob:/book:{"token_id": "a"}', {"code": 503, "message": "down"}, 60)
    urls = _serve(monkeypatch, b'{"bids": [{"price": "0.5", "size": "3"}], "asks": []}')
    result = polymarket.get_order_book(token_id="a")
    assert result["status"] is True and result["data"]["bid_depth"] == 1
    assert len(urls) == 1


@pytest.mark.parametrize("mid", ['"1"', "1", '"0.0005"', '"1e-2"'])
def test_a_midpoint_of_one_or_below_a_cent_is_a_price(fetched, mid):
    fetched(b'{"mid": ' + mid.encode() + b"}", b'{"price": "0.46"}', b'{"price": "0.44"}')
    result = polymarket.get_market_prices(token_id="a")
    assert result["status"] is True and 0 < result["data"]["midpoint"] <= 1


@pytest.mark.parametrize("price", ['"maintenance"', "false", "{}", "-1", '"1.3"', '"NaN"', "true", "null"])
def test_a_last_trade_price_that_is_not_a_number_in_range_is_a_failed_read_and_is_not_kept(fetched, price):
    fetched(b'{"price": ' + price.encode() + b"}", b'{"price": "0"}')
    assert polymarket.get_last_trade_price(token_id="a")["status"] is False
    assert poly_connector._cache == {}
    assert polymarket.get_last_trade_price(token_id="a")["data"]["price"] == 0.0


def test_a_side_price_that_is_not_a_price_is_none_and_is_not_kept(fetched):
    fetched(b'{"mid": "0.55"}', b'{"price": "maintenance"}', b'{"price": "maintenance"}', b'{"price": "0.6"}', b'{"price": "0.5"}')
    first = polymarket.get_market_prices(token_id="a")["data"]
    assert (first["midpoint"], first["buy_price"], first["sell_price"]) == (0.55, None, None)
    second = polymarket.get_market_prices(token_id="a")["data"]
    assert (second["buy_price"], second["sell_price"]) == (0.6, 0.5)


def test_a_batch_of_books_with_a_row_that_is_not_a_book_is_a_failed_read(fetched):
    fetched(b"[null]")
    assert poly_connector.market_orderbooks(["a"]) == {}
    assert poly_connector._cache == {}


@pytest.mark.parametrize(
    ("patched", "call", "reply"),
    [
        ("_gamma_request", lambda: polymarket.get_market_details(market_id="123"), {"message": "maintenance"}),
        ("_clob_request", lambda: polymarket.get_order_book(token_id="a"), {"code": 503, "message": "down"}),
        ("_clob_request", lambda: polymarket.get_last_trade_price(token_id="a"), {"price": "maintenance"}),
    ],
)
def test_every_caller_checks_the_shape_even_when_the_request_layer_is_replaced(monkeypatch, patched, call, reply):
    monkeypatch.setattr(poly_connector, patched, lambda *args, **kwargs: reply)
    result = call()
    assert result["status"] is False and "did not return" in result["message"]


@pytest.mark.parametrize(
    ("api", "endpoint", "reply"),
    [
        ("gamma", "/markets", []),
        ("gamma", "/markets", {"markets": [{"id": "1"}]}),
        ("gamma", "/events", [{"id": "1", "markets": [{"id": "2"}]}]),
        ("gamma", "/series", [{"id": "1"}]),
        ("gamma", "/sports", [{"sport": "nba", "series": "1"}]),
        ("gamma", "/sports/market-types", {"marketTypes": []}),
        ("gamma", "/markets/123", {"id": "123", "question": "Q?"}),
        ("gamma", "/markets/some-slug", {"slug": "some-slug", "conditionId": "0x1"}),
        ("gamma", "/events/9", {"id": "9"}),
        ("clob", "/midpoint", {"mid": "0.0005"}),
        ("clob", "/price", {"price": "0"}),
        ("clob", "/last-trade-price", {"price": "0.65", "side": "BUY"}),
        ("clob", "/books", [{"asset_id": "a", "bids": [], "asks": []}]),
        ("clob", "/book", {"bids": [], "asks": []}),
        ("clob", "/prices-history", {"history": []}),
        ("us", "/v1/markets/x/bbo", {"marketData": {}}),
        ("us", "/v1/events", {"events": []}),
        ("data", "/v2/trades", {"data": []}),
    ],
)
def test_a_valid_reply_and_a_valid_empty_reply_pass_the_shape_check(api, endpoint, reply):
    assert poly_connector._shape_error(api, endpoint, reply) is None


def test_no_caller_reads_past_the_shape_check():
    from sports_skills.markets import _connector as markets_connector

    source = inspect.getsource(poly_connector) + inspect.getsource(markets_connector)
    direct = re.findall(r"(?<!def )\b_(?:gamma|clob|us|data)_request\(", source)
    assert direct == []


def _bytes(reply):
    return json.dumps(reply).encode()


_MARKET = {"id": "12", "question": "Game?", "conditionId": "0x1", "outcomes": ["Yes", "No"], "outcomePrices": [".42", ".58"]}


@pytest.mark.parametrize("asset", [[], {}, [None], True, False, "   ", None])
def test_a_book_batch_row_without_a_usable_asset_id_is_a_failed_read_and_is_not_kept(fetched, claims, asset):
    urls = fetched(_bytes([{"asset_id": asset, "bids": [], "asks": []}]), _bytes([{"asset_id": "a", "bids": [], "asks": []}]))
    assert poly_connector.market_orderbooks(["a"]) == {}
    assert poly_connector._cache == {} and claims == set()
    assert set(poly_connector.market_orderbooks(["a"])) == {"a"}
    assert len(urls) == 2


@pytest.mark.parametrize("price", [True, "NaN", "Infinity", "1.3", {}, "0.5_0", 10**350, "-0.1"])
def test_a_market_with_a_supplied_but_bad_outcome_price_is_a_failed_read_and_is_not_kept(fetched, claims, price):
    fetched(_bytes({**_MARKET, "outcomePrices": [price, ".58"]}), _bytes(_MARKET))
    assert polymarket.get_market_details(market_id="12")["status"] is False
    assert poly_connector._cache == {} and claims == set()
    prices = [o["price"] for o in polymarket.get_market_details(market_id="12")["data"]["outcomes"]]
    assert prices == [0.42, 0.58]


@pytest.mark.parametrize("prices", [None, "", "[]", json.dumps(["0", "1"])])
def test_a_market_without_outcome_prices_or_with_resolved_ones_is_read(fetched, prices):
    fetched(_bytes({**_MARKET, "outcomePrices": prices}))
    assert polymarket.get_market_details(market_id="12")["status"] is True


@pytest.mark.parametrize(
    ("call", "bad", "good"),
    [
        (lambda: polymarket.get_market_details(market_id="12"), {"id": "request-id", "code": 503, "message": "down"}, _MARKET),
        (lambda: polymarket.get_market_details(market_id="12"), {**_MARKET, "events": [None]}, _MARKET),
        (lambda: polymarket.get_sports_events(), [{"id": {}}], []),
        (lambda: polymarket.get_sports_events(), [{"id": True}], []),
        (lambda: polymarket.get_sports_events(), [{"id": "1", "tags": None}], []),
        (lambda: polymarket.get_sports_events(), [{"id": "1", "markets": None}], []),
        (lambda: polymarket.get_sports_events(), [{"id": "1", "markets": [{"unexpected": True}]}], []),
        (lambda: polymarket.get_sports_market_types(), {"marketTypes": [None]}, {"marketTypes": ["moneyline"]}),
        (lambda: polymarket.get_sports_config(), [{"sport": ["nba"], "series": "1"}], [{"sport": "nba", "series": "1"}]),
        (lambda: polymarket.get_order_book(token_id="a"), {"bids": [{"price": ".55", "size": "-4"}], "asks": []}, {"bids": [], "asks": []}),
        (lambda: polymarket.get_order_book(token_id="a"), {"bids": [{"price": ".55", "size": "four"}], "asks": []}, {"bids": [], "asks": []}),
        (lambda: polymarket.get_order_book(token_id="a"), {"bids": [{"price": "high", "size": "4"}], "asks": []}, {"bids": [], "asks": []}),
        (lambda: polymarket.get_order_book(token_id="a"), {"bids": [{"size": "4"}], "asks": []}, {"bids": [], "asks": []}),
    ],
)
def test_a_reply_a_reader_would_trip_on_is_a_failed_read_and_is_not_kept(fetched, claims, call, bad, good):
    fetched(_bytes(bad), _bytes(good))
    assert call()["status"] is False
    assert poly_connector._cache == {} and claims == set()
    assert call()["status"] is True


@pytest.mark.parametrize(
    ("read", "bad", "good"),
    [
        (lambda: poly_connector._data("/v2/trades"), {"data": [{}]}, {"data": [{"side": "BUY", "price": 0.53, "size": 10}]}),
        (lambda: poly_connector._data("/v2/trades"), {"data": [{"side": "BUY", "price": True, "size": 10}]}, {"data": []}),
        (lambda: poly_connector._us_events({}), {"events": [{}]}, {"events": [{"id": "1"}]}),
        (lambda: poly_connector._us_events({}), {"events": [{"id": "1", "markets": [{"bestBidQuote": {"value": True}}]}]}, {"events": []}),
    ],
)
def test_a_trades_or_us_events_row_a_reader_would_trip_on_is_a_failed_read(fetched, claims, read, bad, good):
    fetched(_bytes(bad), _bytes(good))
    assert "unexpected reply" in json.dumps(read())
    assert poly_connector._cache == {} and claims == set()
    assert "unexpected reply" not in json.dumps(read())


@pytest.mark.parametrize("bid", [True, 10**350, "0.5_0", "NaN", {}, {"value": "1.3"}])
def test_a_us_live_quote_supplied_but_bad_is_a_price_error_and_is_not_kept(fetched, claims, bid):
    fetched(_bytes({"marketData": {"bestBid": bid, "bestAsk": ".6"}}), _bytes({"marketData": {"bestBid": ".5", "bestAsk": ".6"}}))
    market = {"slug": "test", "outcomes": ["A", "B"]}
    first = poly_connector._normalize_us_market(market, live_prices=True)
    assert "price_error" in first and [s["mid"] for s in first["sides"]] == [None, None]
    assert poly_connector._cache == {} and claims == set()
    assert [s["mid"] for s in poly_connector._normalize_us_market(market, live_prices=True)["sides"]] == [0.55, 0.45]


def test_a_us_live_quote_that_is_absent_is_no_quote_not_a_failure(fetched):
    fetched(_bytes({"marketData": {"bestBid": None, "bestAsk": ".6"}}))
    result = poly_connector._normalize_us_market({"slug": "test", "outcomes": ["A", "B"]}, live_prices=True)
    assert "price_error" not in result and result["sides"][0]["ask"] == 0.6


@pytest.mark.parametrize("price", ["1.0000000000000001", "-1e-400", "-0.0001"])
def test_a_last_trade_just_outside_zero_to_one_is_refused_on_its_exact_value(fetched, price):
    fetched(_bytes({"price": price}), _bytes({"price": "1"}))
    assert polymarket.get_last_trade_price(token_id="a")["status"] is False
    assert polymarket.get_last_trade_price(token_id="a")["data"]["price"] == 1.0


def test_a_level_of_size_zero_is_no_depth(fetched):
    fetched(_bytes({"bids": [{"price": ".55", "size": "0"}, {"price": ".50", "size": "7"}], "asks": [{"price": ".57", "size": "0"}]}))
    book = polymarket.get_order_book(token_id="a")["data"]
    assert book["best_bid"] == 0.5 and book["bids"] == [{"price": 0.5, "size": 7.0}]
    assert book["asks"] == [] and book["best_ask"] == 0 and (book["bid_depth"], book["ask_depth"]) == (1, 0)


def test_an_empty_sports_list_is_a_failed_read_and_is_not_kept(fetched, claims):
    urls = fetched(b"[]", _bytes([{"sport": "nba", "series": "1"}]))
    assert polymarket.get_sports_config()["status"] is False
    assert poly_connector._cache == {} and claims == set()
    assert polymarket.get_sports_config()["data"]["count"] == 1
    assert len(urls) == 2


@pytest.mark.parametrize("stale", [{}, {"nba": "1"}, ["nba"]])
def test_a_stale_derived_sports_config_is_built_again(monkeypatch, fetched, stale):
    urls = fetched(_bytes([{"sport": "nba", "series": "1"}]))
    monkeypatch.setattr(poly_connector, "_cache", {"sports_config": (stale, float("inf"))})
    assert polymarket.get_sports_config()["data"]["count"] == 1
    assert len(urls) == 1


def test_a_midpoint_too_small_for_a_float_is_a_failed_read_not_a_zero_price(fetched, claims):
    urls = fetched(_bytes({"mid": "1e-400"}), _bytes({"mid": "1e-400"}))
    for _ in range(2):
        result = polymarket.get_market_prices(token_ids=["test"])
        assert result["status"] is False
    assert poly_connector._cache == {} and claims == set() and len(urls) == 2


@pytest.mark.parametrize(
    ("call", "bad", "good"),
    [
        (lambda: polymarket.get_market_details(market_id="12"), {**_MARKET, "outcomePrices": ["1e-400", ".58"]}, _MARKET),
        (lambda: polymarket.get_last_trade_price(token_id="a"), {"price": "1e-400"}, {"price": "0"}),
        (lambda: polymarket.get_order_book(token_id="a"), {"bids": [{"price": ".5", "size": "-1e-400"}], "asks": []}, {"bids": [], "asks": []}),
        (lambda: polymarket.get_order_book(token_id="a"), {"bids": [{"price": ".5", "size": "1e-400"}], "asks": []}, {"bids": [], "asks": []}),
        (
            lambda: polymarket.get_market_details(market_id="12"),
            {"id": "request-id", "question": "  ", "code": 503, "message": "down"},
            {"id": "12", "question": "Home?"},
        ),
        (
            lambda: polymarket.get_market_details(market_id="12"),
            {"id": "request-id", "conditionId": "", "code": 503, "message": "down"},
            {"id": "12", "conditionId": "0x1"},
        ),
        (polymarket.get_sports_config, [{"sport": "nba", "series": []}], [{"sport": "nba", "series": "1"}]),
    ],
)
def test_an_underflowing_number_or_a_blank_text_is_a_failed_read_and_is_not_kept(fetched, claims, call, bad, good):
    fetched(_bytes(bad), _bytes(good))
    assert call()["status"] is False
    assert poly_connector._cache == {} and claims == set()
    assert call()["status"] is True


def test_a_trade_of_negative_size_is_a_failed_read(fetched, claims):
    fetched(_bytes({"data": [{"side": "SELL", "price": ".2", "size": -5}]}), _bytes({"data": []}))
    assert "unexpected reply" in json.dumps(poly_connector._data("/v2/trades"))
    assert poly_connector._cache == {} and claims == set()


def test_a_us_last_trade_supplied_but_bad_is_a_price_error(fetched):
    fetched(_bytes({"marketData": {"bestBid": ".5", "bestAsk": ".6", "lastTradePx": True}}))
    result = poly_connector._normalize_us_market({"slug": "test", "outcomes": ["A", "B"]}, live_prices=True)
    assert "price_error" in result


def test_a_numeric_id_of_zero_is_a_usable_id(fetched):
    fetched(_bytes([{"asset_id": 0, "bids": [], "asks": []}]))
    assert set(poly_connector.market_orderbooks(["0"])) == {0}


def test_a_json_number_that_parses_to_minus_zero_is_shown_as_zero(fetched):
    fetched(b'{"price": -1e-400}')
    result = polymarket.get_last_trade_price(token_id="a")
    price = result["data"]["price"]
    assert price == 0 and math.copysign(1, price) == 1 and "-0" not in result["message"]


@pytest.mark.parametrize(
    "stale", [{"": {}}, {" ": {"series": "1", "tags": "", "ordering": ""}}, {"nba": {}}, {"nba": {"series": []}}]
)
def test_a_derived_sports_config_without_codes_or_fields_is_built_again(monkeypatch, fetched, stale):
    urls = fetched(_bytes([{"sport": "nba", "series": "1"}]))
    monkeypatch.setattr(poly_connector, "_cache", {"sports_config": (stale, float("inf"))})
    assert [s["sport"] for s in polymarket.get_sports_config()["data"]["sports"]] == ["nba"]
    assert len(urls) == 1


def test_one_bad_book_in_a_batch_is_named_and_the_good_one_is_still_priced(monkeypatch):
    from sports_skills.markets import _connector as markets_connector

    monkeypatch.setattr(poly_connector, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    good = {"asset_id": "one", "bids": [], "asks": [{"price": ".40", "size": "5"}]}
    bad = {"asset_id": "two", "bids": [], "asks": [{"price": ".60", "size": "-2"}]}

    def fetch(url, limiter, body=None):
        if url.split("?")[0].endswith("/books"):
            return _bytes([good, bad]), None
        return _bytes(good if "token_id=one" in url else bad), None

    monkeypatch.setattr(poly_connector, "_http_fetch", fetch)
    game = {
        "event_id": "e1",
        "contracts": {"polymarket": {"home": "one", "away": "two"}},
        "identity": {"home": {"name": "Home"}, "away": {"name": "Away"}},
        "notes": [],
    }
    quotes = markets_connector._slate_asks([game])
    assert [(q["identifier"], q["ask"]) for q in quotes["e1"]] == [("one", 0.4)]
    assert len(game["notes"]) == 1 and "two" in game["notes"][0] and "failed" in game["notes"][0]


def test_a_book_price_of_minus_zero_is_shown_as_zero(fetched):
    fetched(_bytes({"bids": [{"price": "-0", "size": "5"}], "asks": []}))
    price = polymarket.get_order_book(token_id="a")["data"]["bids"][0]["price"]
    assert price == 0 and math.copysign(1, price) == 1


def _listed(**fields):
    """The outcomes of a market as listed, by name: (price, buy_price or "absent")."""
    row = {"active": True, "closed": False, **_MARKET, **fields}
    outcomes = poly_connector._normalize_market(row)["outcomes"]
    return {o["name"]: (o["price"], o.get("buy_price", "absent")) for o in outcomes}


def test_a_listing_gives_what_a_buyer_pays_for_each_outcome():
    """Dallas at Golden State on Dec 22, 2026: listed 57.5 and 42.5, but the offers were 58 and 43."""
    assert _listed(outcomes=["Mavericks", "Warriors"], outcomePrices=["0.575", "0.425"], bestBid=0.57, bestAsk=0.58) == {
        "Mavericks": (0.575, 0.58),
        "Warriors": (0.425, 0.43),
    }


@pytest.mark.parametrize(
    "quotes, buy_prices",
    [
        ({"bestBid": 0.41, "bestAsk": 0.43}, (0.43, 0.59)),
        # Ten cents apart is the widest book whose offers are given.
        ({"bestBid": 0.3, "bestAsk": 0.4}, (0.4, 0.7)),
        ({"bestBid": 0.3, "bestAsk": 0.401}, ("absent", "absent")),
        # Ausar Thompson over 4.5 points, Dec 22, 2026: the two sides would read 97 and 99.
        ({"bestBid": 0.01, "bestAsk": 0.97}, ("absent", "absent")),
        # Nobody sells one of the outcomes.
        ({"bestBid": None, "bestAsk": 0.001}, ("absent", "absent")),
        ({"bestBid": 0, "bestAsk": 0.001}, ("absent", "absent")),
        ({"bestBid": 0.999, "bestAsk": 1}, ("absent", "absent")),
        # Not a quote: the listing says nothing about a buyer's price.
        ({}, ("absent", "absent")),
        ({"bestBid": 0, "bestAsk": 1}, ("absent", "absent")),
        ({"bestBid": "x", "bestAsk": "1.3"}, ("absent", "absent")),
        # A crossed pair is no book.
        ({"bestBid": 0.6, "bestAsk": 0.5}, ("absent", "absent")),
        # A market that no longer trades keeps its last prices only.
        ({"bestBid": 0.41, "bestAsk": 0.43, "closed": True}, ("absent", "absent")),
        ({"bestBid": 0.41, "bestAsk": 0.43, "active": False}, ("absent", "absent")),
        # The quotes are the first outcome's; a third outcome has none of its own.
        ({"bestBid": 0.41, "bestAsk": 0.43, "outcomes": ["A", "B", "C"]}, ("absent", "absent")),
    ],
)
def test_only_a_two_sided_book_with_near_quotes_has_buy_prices(quotes, buy_prices):
    listed = [o.get("buy_price", "absent") for o in poly_connector._normalize_market({"active": True, "closed": False, **_MARKET, **quotes})["outcomes"]]
    assert tuple(listed[:2]) == buy_prices
