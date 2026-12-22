"""Unit tests for the prophetx module (no network)."""

import io
import json
import os
import urllib.error
from unittest.mock import patch

import pytest

from sports_skills.prophetx import _connector
from sports_skills.prophetx._connector import (
    _american_to_probability,
    _normalize_event,
    _normalize_market,
    _request,
    _unwrap,
    get_market,
    get_markets,
    get_sports_config,
    get_todays_events,
    get_tournaments,
    search_markets,
)


@pytest.fixture(autouse=True)
def _clean_state():
    """Isolate cache and rate limiter between tests."""
    _connector._cache.clear()
    _connector._rate_limiter.tokens = _connector._rate_limiter.max_tokens
    yield
    _connector._cache.clear()


# ============================================================
# Fixtures (shapes observed live on 2026-08-13)
# ============================================================


def _tournament(tid, name, sport_id, sport_name):
    return {
        "id": tid,
        "name": name,
        "sport": {"id": sport_id, "name": sport_name},
        "category": {"id": 0, "name": "N/A"},
    }


def _tournaments_page(items, next_cursor):
    return {"next": next_cursor, "data": {"tournaments": items}}


def _event(eid, name="Bengals at Eagles", scheduled="2026-08-13T23:00:00Z"):
    return {
        "id": eid,
        "name": name,
        "tournament": {"id": 27, "name": "NFL"},
        "scheduled": scheduled,
        "status": "not_started",
        "competitors": [
            {"id": 11, "name": "Eagles", "displayName": "Philadelphia Eagles", "seq": 0, "abbreviation": "PHI"},
            {"id": 12, "name": "Bengals", "displayName": "Cincinnati Bengals", "seq": 1, "abbreviation": "CIN"},
        ],
        "venue": {"name": "Lincoln Financial Field", "countryCode": "<nil>"},
    }


def _market_v1(event_id=19742):
    return {
        "id": 219,
        "name": "Moneyline",
        "status": "active",
        "type": "moneyline",
        "sportEventId": event_id,
        "totalStake": 7156.789999999998,
        "highRisk": False,
        "selections": [None, None],
        "outcomes": [{"id": 4, "competitorId": 11}, {"id": 5, "competitorId": 12}],
    }


def _market_v2(event_id=19742):
    market = _market_v1(event_id)
    market.update(
        {
            "subType": "moneyline",
            "categoryID": 3,
            "categoryName": "Game Lines",
            "marketLines": [
                {
                    "id": 219,
                    "name": "Spread -2.5",
                    "line": -2.5,
                    "selections": [None, None],
                    "outcomes": [
                        {
                            "id": 1714,
                            "displayName": "Eagles -2.5",
                            "competitorId": 11,
                            "line": -2.5,
                            "displayLine": "-2.5",
                            "lineID": "a" * 32,
                        }
                    ],
                }
            ],
        }
    )
    return market


# ============================================================
# Envelope tolerance (schema drift)
# ============================================================


class TestUnwrap:
    def test_object_data(self):
        items, cursor = _unwrap({"next": 27, "data": {"tournaments": [{"id": 1}]}}, "tournaments")
        assert items == [{"id": 1}]
        assert cursor == 27

    def test_list_data(self):
        items, cursor = _unwrap({"next": "123_9", "data": [{"id": 9}]}, "events")
        assert items == [{"id": 9}]
        assert cursor == "123_9"

    def test_empty_body(self):
        items, cursor = _unwrap({}, "events")
        assert items == []
        assert cursor is None

    def test_missing_key_in_object(self):
        items, _ = _unwrap({"data": {"other": []}}, "markets")
        assert items == []

    def test_drifted_payload_fails_closed(self):
        items, _ = _unwrap({"data": {"markets": "not-a-list"}}, "markets")
        assert items is None
        items, _ = _unwrap("garbage", "markets")
        assert items is None


class TestSchemaDriftCommands:
    @patch("sports_skills.prophetx._connector._request")
    def test_markets_drift_fails_closed(self, mock_request):
        mock_request.return_value = {"data": {"markets": "not-a-list"}}
        result = get_markets({"params": {"event_id": 1}})
        assert result["status"] is False
        assert "schema drift" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_tournaments_drift_fails_closed(self, mock_request):
        mock_request.return_value = {"data": {"tournaments": 42}}
        result = get_tournaments({"params": {}})
        assert result["status"] is False
        assert "schema drift" in result["message"]


# ============================================================
# HTTP layer: retries, backoff, 403 fail-closed, malformed JSON, caching
# ============================================================


def _http_error(code, body=b'{"error":"boom","error_code":10001}', headers=None):
    return urllib.error.HTTPError(
        url="https://cash.api.prophetx.co/x",
        code=code,
        msg="err",
        hdrs=headers,
        fp=io.BytesIO(body),
    )


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestRequestLayer:
    @patch("sports_skills.prophetx._connector.time.sleep")
    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_retries_on_5xx_then_succeeds(self, mock_urlopen, mock_sleep):
        mock_urlopen.side_effect = [
            _http_error(503),
            _FakeResponse(json.dumps({"data": {"tournaments": []}}).encode()),
        ]
        result = _request("/v1/tournaments", ttl=0)
        assert result == {"data": {"tournaments": []}}
        assert mock_urlopen.call_count == 2
        assert mock_sleep.called  # backoff happened

    @patch("sports_skills.prophetx._connector.time.sleep")
    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_429_retries_then_gives_up(self, mock_urlopen, mock_sleep):
        mock_urlopen.side_effect = [_http_error(429), _http_error(429), _http_error(429)]
        result = _request("/v1/tournaments", ttl=0)
        assert result["error"] is True
        assert result["status_code"] == 429
        assert mock_urlopen.call_count == 3  # initial + 2 retries

    @patch("sports_skills.prophetx._connector.time.sleep")
    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_403_fails_closed_without_retry(self, mock_urlopen, mock_sleep):
        mock_urlopen.side_effect = [_http_error(403)]
        result = _request("/v1/tournaments", ttl=0)
        assert result["error"] is True
        assert result["status_code"] == 403
        assert "Not retrying" in result["message"]
        assert mock_urlopen.call_count == 1

    @patch("sports_skills.prophetx._connector.time.sleep")
    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_404_no_retry(self, mock_urlopen, mock_sleep):
        mock_urlopen.side_effect = [_http_error(404)]
        result = _request("/v1/events/999999999/markets", ttl=0)
        assert result["error"] is True
        assert result["status_code"] == 404
        assert "10001" in result["message"]
        assert mock_urlopen.call_count == 1

    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_malformed_json_is_error_envelope(self, mock_urlopen):
        mock_urlopen.return_value = _FakeResponse(b"<html>WAF says hi</html>")
        result = _request("/v1/tournaments", ttl=0)
        assert result["error"] is True
        assert "Malformed JSON" in result["message"]

    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_caching_second_call_skips_network(self, mock_urlopen):
        mock_urlopen.return_value = _FakeResponse(json.dumps({"data": {"tournaments": []}}).encode())
        first = _request("/v1/tournaments", params={"limit": 5}, ttl=300)
        second = _request("/v1/tournaments", params={"limit": 5}, ttl=300)
        assert first == second
        assert mock_urlopen.call_count == 1

    @patch("sports_skills.prophetx._connector._rate_limiter.acquire")
    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_throttle_acquired_per_network_call(self, mock_urlopen, mock_acquire):
        mock_urlopen.return_value = _FakeResponse(json.dumps({"data": {"tournaments": []}}).encode())
        _request("/v1/tournaments", ttl=0)
        assert mock_acquire.called

    def test_rate_limiter_is_conservative(self):
        # 8 tokens at 4/s: one NBA lookup (~23 requests) no longer waits ~6 s,
        # still well under any rate a public API would throttle at.
        assert _connector._rate_limiter.max_tokens <= 8
        assert _connector._rate_limiter.refill_rate <= 4.0


# ============================================================
# Read-only guard (unsupported write attempts)
# ============================================================


class TestReadOnlyGuard:
    @patch("sports_skills.prophetx._connector.urllib.request.urlopen")
    def test_requests_are_get_and_unauthenticated(self, mock_urlopen):
        mock_urlopen.return_value = _FakeResponse(json.dumps({"data": {"tournaments": []}}).encode())
        _request("/v1/tournaments", ttl=0)
        request_obj = mock_urlopen.call_args[0][0]
        assert request_obj.get_method() == "GET"
        assert not request_obj.has_header("Authorization")

    def test_no_write_commands_exposed(self):
        import sports_skills.prophetx as prophetx

        public = [name for name in dir(prophetx) if not name.startswith("_")]
        forbidden = ("place", "create", "cancel", "order", "wager", "trade", "bet")
        for name in public:
            assert not any(word in name.lower() for word in forbidden), name


# ============================================================
# Pagination
# ============================================================


class TestPagination:
    @patch("sports_skills.prophetx._connector._request")
    def test_tournaments_follow_int_cursor(self, mock_request):
        page1 = _tournaments_page([_tournament(i, f"T{i}", 1, "Soccer") for i in range(1, 51)], 50)
        page2 = _tournaments_page([_tournament(i, f"T{i}", 1, "Soccer") for i in range(51, 61)], None)
        mock_request.side_effect = [page1, page2]

        result = get_tournaments({"params": {"limit": 60}})
        assert result["status"] is True
        assert result["data"]["count"] == 60
        assert mock_request.call_count == 2
        second_params = mock_request.call_args_list[1].kwargs.get("params") or mock_request.call_args_list[1][0][1]
        assert second_params["next"] == 50

    @patch("sports_skills.prophetx._connector._request")
    def test_limit_stops_paging(self, mock_request):
        page1 = _tournaments_page([_tournament(i, f"T{i}", 1, "Soccer") for i in range(1, 11)], 10)
        mock_request.side_effect = [page1]
        result = get_tournaments({"params": {"limit": 10}})
        assert result["status"] is True
        assert mock_request.call_count == 1

    @patch("sports_skills.prophetx._connector._request")
    def test_events_follow_string_cursor_and_partial_on_later_failure(self, mock_request):
        page1 = {"next": "1765662000_19742", "data": [_event(i) for i in range(1, 51)]}
        boom = {"error": True, "status_code": 500, "message": "upstream"}
        mock_request.side_effect = [page1, boom]

        from sports_skills.prophetx._connector import get_events

        result = get_events({"params": {"tournament_id": 27, "limit": 100}})
        assert result["status"] is True
        assert result["data"]["count"] == 50  # partial preserved

    @patch("sports_skills.prophetx._connector._request")
    def test_first_page_failure_is_error(self, mock_request):
        mock_request.return_value = {"error": True, "status_code": 503, "message": "down"}
        from sports_skills.prophetx._connector import get_events

        result = get_events({"params": {"tournament_id": 27}})
        assert result["status"] is False
        assert "503" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_paged_fetch_exposes_resume_cursor(self, mock_request):
        page1 = _tournaments_page([_tournament(i, f"T{i}", 1, "Soccer") for i in range(1, 51)], 50)
        mock_request.side_effect = [page1]
        result = get_tournaments({"params": {"limit": 50}})
        assert result["status"] is True
        assert result["data"]["next"] == 50  # caller can resume past `limit`


# ============================================================
# Path-parameter validation
# ============================================================


class TestIdValidation:
    def test_non_integer_ids_fail_gracefully(self):
        from sports_skills.prophetx._connector import get_events

        result = get_events({"params": {"tournament_id": "27/events"}})
        assert result["status"] is False
        assert "integer" in result["message"]

        result = get_markets({"params": {"event_id": "19742/../admin"}})
        assert result["status"] is False
        assert "integer" in result["message"]

        result = get_market({"params": {"event_id": "abc", "market_id": 219}})
        assert result["status"] is False
        assert "integer" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_numeric_strings_accepted(self, mock_request):
        mock_request.return_value = {"data": {"markets": [_market_v1(19742)]}}
        result = get_markets({"params": {"event_id": "19742"}})
        assert result["status"] is True


# ============================================================
# Empty results
# ============================================================


class TestEmptyResults:
    @patch("sports_skills.prophetx._connector._request")
    def test_tournament_without_events_empty_body(self, mock_request):
        mock_request.return_value = {}
        from sports_skills.prophetx._connector import get_events

        result = get_events({"params": {"tournament_id": 4}})
        assert result["status"] is True
        assert result["data"]["events"] == []
        assert result["data"]["count"] == 0


# ============================================================
# v2 -> v1 fallback
# ============================================================


class TestV2Fallback:
    @patch("sports_skills.prophetx._connector._request")
    def test_v2_error_falls_back_to_v1(self, mock_request):
        def route(endpoint, params=None, ttl=60):
            if endpoint.startswith("/v2/"):
                return {"error": True, "status_code": 500, "message": "v2 down"}
            return {"data": {"markets": [_market_v1()]}}

        mock_request.side_effect = route
        result = get_markets({"params": {"event_id": 19742, "api_version": "v2"}})
        assert result["status"] is True
        assert result["data"]["api_version"] == "v1"
        assert "fell back" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_v2_drift_falls_back_to_v1(self, mock_request):
        def route(endpoint, params=None, ttl=60):
            if endpoint.startswith("/v2/"):
                return {"data": {"markets": "drifted"}}
            return {"data": {"markets": [_market_v1()]}}

        mock_request.side_effect = route
        result = get_markets({"params": {"event_id": 19742, "api_version": "v2"}})
        assert result["status"] is True
        assert result["data"]["api_version"] == "v1"

    @patch("sports_skills.prophetx._connector._request")
    def test_v2_success_stays_v2(self, mock_request):
        mock_request.return_value = {"data": {"markets": [_market_v2()]}}
        result = get_markets({"params": {"event_id": 19742, "api_version": "v2"}})
        assert result["status"] is True
        assert result["data"]["api_version"] == "v2"
        market = result["data"]["markets"][0]
        assert market["category"] == "Game Lines"
        assert market["market_lines"][0]["outcomes"][0]["line"] == -2.5

    def test_invalid_api_version_rejected(self):
        result = get_markets({"params": {"event_id": 1, "api_version": "v3"}})
        assert result["status"] is False


# ============================================================
# Normalization
# ============================================================


class TestNormalization:
    def test_event_home_away_by_seq(self):
        normalized = _normalize_event(_event(19742))
        assert normalized["home"] == "Philadelphia Eagles"
        assert normalized["away"] == "Cincinnati Bengals"
        assert normalized["tournament"] == "NFL"
        assert normalized["scheduled"] == "2026-08-13T23:00:00Z"
        assert normalized["_raw"]["venue"]["countryCode"] == "<nil>"
        assert normalized["retrieved_at"]
        assert "prophetx.co" in normalized["source_url"]

    def test_market_key_combines_event_and_type_id(self):
        normalized = _normalize_market(_market_v1(19742), api_version="v1")
        assert normalized["id"] == 219
        assert normalized["market_key"] == "19742:219"
        assert normalized["event_id"] == 19742
        assert normalized["type"] == "moneyline"
        assert normalized["total_stake"] == pytest.approx(7156.79, abs=0.01)

    def test_null_selections_tolerated(self):
        normalized = _normalize_market(_market_v1(), api_version="v1")
        assert normalized["selections_available"] is False
        for outcome in normalized["outcomes"]:
            assert outcome.get("selections") is None
            assert "odds_american" not in outcome

    def test_populated_selection_derives_probability(self):
        market = _market_v1()
        market["selections"] = [{"odds": -150, "stake": 100}, {"odds": 130, "stake": 50}]
        normalized = _normalize_market(market, api_version="v1")
        assert normalized["selections_available"] is True
        fav, dog = normalized["outcomes"]
        assert fav["selections"]["odds_american"] == -150
        assert fav["selections"]["implied_probability"] == 0.6
        assert dog["selections"]["implied_probability"] == pytest.approx(0.4348, abs=0.0001)
        assert fav["selections"]["_raw"] == {"odds": -150, "stake": 100}

    def test_american_to_probability(self):
        assert _american_to_probability(-150) == 0.6
        assert _american_to_probability(100) == 0.5
        assert _american_to_probability(0) is None
        assert _american_to_probability("n/a") is None
        # Sub-100 magnitudes are not valid American odds (upstream echoes the
        # LINE in the odds field on alt-line selections, e.g. 4.5 on a Run Line).
        assert _american_to_probability(4.5) is None
        assert _american_to_probability(-99) is None

    def test_line_echoed_in_odds_field_is_not_a_price(self):
        market = _market_v1()
        market["selections"] = [
            [{"odds": 4.5, "line": 4.5, "displayOdds": "+4.5", "stake": 26.67}],
            [{"odds": -110, "stake": 50}],
        ]
        normalized = _normalize_market(market, api_version="v1")
        line_echo, real_price = normalized["outcomes"]
        assert line_echo["selections"][0]["odds_american"] is None
        assert line_echo["selections"][0]["implied_probability"] is None
        assert line_echo["selections"][0]["stake"] == 26.67  # stake still surfaced
        assert real_price["selections"][0]["odds_american"] == -110


# ============================================================
# get_market (filter from event payload)
# ============================================================


class TestGetMarket:
    @patch("sports_skills.prophetx._connector._request")
    def test_finds_by_id_and_key(self, mock_request):
        mock_request.return_value = {"data": {"markets": [_market_v1(19742)]}}
        by_id = get_market({"params": {"event_id": 19742, "market_id": 219}})
        assert by_id["status"] is True
        by_key = get_market({"params": {"event_id": 19742, "market_id": "19742:219"}})
        assert by_key["status"] is True

    @patch("sports_skills.prophetx._connector._request")
    def test_missing_market_errors(self, mock_request):
        mock_request.return_value = {"data": {"markets": [_market_v1(19742)]}}
        result = get_market({"params": {"event_id": 19742, "market_id": 999}})
        assert result["status"] is False
        assert "not found" in result["message"]

    def test_required_params(self):
        assert get_market({"params": {"market_id": 1}})["status"] is False
        assert get_market({"params": {"event_id": 1}})["status"] is False


# ============================================================
# Composite commands
# ============================================================


class TestSearchAndToday:
    def _route(self, endpoint, params=None, ttl=60):
        if endpoint == "/v1/tournaments":
            return _tournaments_page(
                [
                    _tournament(27, "NFL", 16, "American Football"),
                    _tournament(3, "MLB", 3, "Baseball"),
                ],
                None,
            )
        if endpoint.startswith("/v1/tournaments/27/events"):
            return {"next": None, "data": [_event(19742)]}
        if endpoint.startswith("/v1/tournaments/3/events"):
            return {"next": None, "data": []}
        if endpoint.startswith("/v1/events/19742/markets"):
            return {"data": {"markets": [_market_v1(19742)]}}
        raise AssertionError(f"unexpected endpoint {endpoint}")

    @patch("sports_skills.prophetx._connector._request")
    def test_search_by_sport_and_query(self, mock_request):
        mock_request.side_effect = self._route
        result = search_markets({"params": {"sport": "nfl", "query": "eagles"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1
        market = result["data"]["markets"][0]
        assert market["event_name"] == "Bengals at Eagles"
        assert market["tournament"] == "NFL"

    @patch("sports_skills.prophetx._connector._request")
    def test_search_unknown_sport_errors(self, mock_request):
        result = search_markets({"params": {"sport": "quidditch"}})
        assert result["status"] is False
        assert "Unknown sport" in result["message"]
        assert mock_request.call_count == 0

    @patch("sports_skills.prophetx._connector._request")
    def test_search_no_match_is_empty_success(self, mock_request):
        mock_request.side_effect = self._route
        result = search_markets({"params": {"sport": "nfl", "query": "zebras"}})
        assert result["status"] is True
        assert result["data"]["markets"] == []

    @patch("sports_skills.prophetx._connector._request")
    def test_search_multi_token_query_matches_across_haystack(self, mock_request):
        # compare_odds builds "<away> <home>" queries — tokens are not
        # contiguous in "Bengals at Eagles", so matching must be token-AND.
        mock_request.side_effect = self._route
        result = search_markets({"params": {"sport": "nfl", "query": "Bengals Eagles"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1

        mock_request.side_effect = self._route
        result = search_markets({"params": {"sport": "nfl", "query": "Bengals zebras"}})
        assert result["data"]["markets"] == []

    @patch("sports_skills.prophetx._connector._request")
    def test_league_alias_ranks_intended_tournament_into_scan_window(self, mock_request):
        # 13 alphabetical soccer tournaments ahead of Premier League would push
        # it past the 12-tournament scan cap without LEAGUE_HINTS ranking.
        fillers = [_tournament(100 + i, f"A-League {i:02d}", 1, "Soccer") for i in range(13)]
        epl = _tournament(47, "Premier League", 1, "Soccer")

        def route(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments":
                return _tournaments_page(fillers + [epl], None)
            if endpoint.startswith("/v1/tournaments/47/events"):
                return {"next": None, "data": [_event(555, name="Arsenal vs Coventry")]}
            if endpoint.startswith("/v1/tournaments/1"):
                return {"next": None, "data": []}
            if endpoint.startswith("/v1/events/555/markets"):
                return {"data": {"markets": [_market_v1(555)]}}
            raise AssertionError(f"unexpected endpoint {endpoint}")

        mock_request.side_effect = route
        result = search_markets({"params": {"sport": "epl", "query": "arsenal"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1
        assert result["data"]["markets"][0]["event_name"] == "Arsenal vs Coventry"

    @patch("sports_skills.prophetx._connector._request")
    def test_search_league_alias_keeps_only_that_league(self, mock_request):
        def route(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments":
                return _tournaments_page(
                    [
                        _tournament(61, "College Basketball", 2, "Basketball"),
                        _tournament(62, "NBA", 2, "Basketball"),
                    ],
                    None,
                )
            if endpoint.startswith("/v1/tournaments/61/events"):
                return {"next": None, "data": [_event(610, name="Duke at Kansas")]}
            if endpoint.startswith("/v1/tournaments/62/events"):
                return {"next": None, "data": [_event(620, name="Knicks at Hornets")]}
            if endpoint.startswith("/v1/events/610/markets"):
                return {"data": {"markets": [_market_v1(610)]}}
            if endpoint.startswith("/v1/events/620/markets"):
                return {"data": {"markets": [_market_v1(620)]}}
            raise AssertionError(f"unexpected endpoint {endpoint}")

        mock_request.side_effect = route
        result = search_markets({"params": {"sport": "nba"}})
        assert result["status"] is True
        assert [m["event_name"] for m in result["data"]["markets"]] == ["Knicks at Hornets"]

    @patch("sports_skills.prophetx._connector._request")
    def test_search_status_filter_applies_non_open_values(self, mock_request):
        closed = _market_v1(19742)
        closed["id"] = 258
        closed["status"] = "closed"

        def route(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments":
                return _tournaments_page([_tournament(27, "NFL", 16, "American Football")], None)
            if endpoint.startswith("/v1/tournaments/27/events"):
                return {"next": None, "data": [_event(19742)]}
            if endpoint.startswith("/v1/events/19742/markets"):
                return {"data": {"markets": [_market_v1(19742), closed]}}
            raise AssertionError(f"unexpected endpoint {endpoint}")

        mock_request.side_effect = route
        result = search_markets({"params": {"sport": "nfl", "status": "closed"}})
        assert result["status"] is True
        assert [m["status"] for m in result["data"]["markets"]] == ["closed"]

        mock_request.side_effect = route
        result = search_markets({"params": {"sport": "nfl", "status": "all"}})
        assert result["data"]["count"] == 2

    @patch("sports_skills.prophetx._connector._request")
    def test_todays_events_filters_by_utc_date(self, mock_request):
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).strftime("%Y-%m-%dT12:00:00Z")

        def route(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments":
                return _tournaments_page([_tournament(27, "NFL", 16, "American Football")], None)
            if endpoint.startswith("/v1/tournaments/27/events"):
                return {
                    "next": None,
                    "data": [
                        _event(1, scheduled=today),
                        _event(2, scheduled="2020-01-01T12:00:00Z"),
                    ],
                }
            raise AssertionError(f"unexpected endpoint {endpoint}")

        mock_request.side_effect = route
        result = get_todays_events({"params": {"sport": "nfl"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1
        assert result["data"]["events"][0]["id"] == 1

    @patch("sports_skills.prophetx._connector._request")
    def test_todays_events_league_alias_keeps_only_that_league(self, mock_request):
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).strftime("%Y-%m-%dT12:00:00Z")
        leagues = {
            61: "College Basketball",
            62: "NBA",
            63: "WNBA",
        }

        def route(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments":
                return _tournaments_page(
                    [_tournament(tid, name, 2, "Basketball") for tid, name in leagues.items()], None
                )
            for tid in leagues:
                if endpoint.startswith(f"/v1/tournaments/{tid}/events"):
                    return {"next": None, "data": [_event(tid, scheduled=today)]}
            raise AssertionError(f"unexpected endpoint {endpoint}")

        mock_request.side_effect = route
        result = get_todays_events({"params": {"sport": "nba"}})
        assert [e["id"] for e in result["data"]["events"]] == [62]

        mock_request.side_effect = route
        result = get_todays_events({"params": {"sport": "basketball"}})
        assert sorted(e["id"] for e in result["data"]["events"]) == [61, 62, 63]

    @patch("sports_skills.prophetx._connector._request")
    def test_league_alias_reads_tournaments_past_the_first_200(self, mock_request):
        # ProphetX lists ~480 tournaments; WNBA sat at #298 and College Football at #205.
        fillers = [_tournament(1000 + i, f"Filler {i:03d}", 2, "Basketball") for i in range(250)]
        wnba = _tournament(64, "WNBA", 2, "Basketball")
        pages = [fillers[i : i + 50] for i in range(0, 250, 50)] + [[wnba]]

        def route(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments":
                page = (params or {}).get("next") or 0
                return _tournaments_page(pages[page], page + 1 if page + 1 < len(pages) else None)
            raise AssertionError(f"unexpected endpoint {endpoint}")

        mock_request.side_effect = route
        tournaments, err = _connector._scan_tournaments("wnba")
        assert err is None
        assert [t["id"] for t in tournaments] == [64]

    @patch("sports_skills.prophetx._connector._request")
    def test_league_alias_scans_the_league_before_its_side_tournaments(self, mock_request):
        mock_request.return_value = _tournaments_page(
            [_tournament(1, "NBA Props", 2, "Basketball"), _tournament(2, "NBA", 2, "Basketball")], None
        )
        tournaments, err = _connector._scan_tournaments("nba")
        assert err is None
        assert [t["name"] for t in tournaments] == ["NBA", "NBA Props"]

    def _league_with_props(self, endpoint, params=None, ttl=60):
        if endpoint == "/v1/tournaments":
            return _tournaments_page(
                [_tournament(i, name, 16, "American Football") for i, name in ((27, "NFL"), (28, "NFL Props"), (29, "NFL Futures"))],
                None,
            )
        if endpoint == "/v1/tournaments/27/events":
            return {"next": None, "data": [_event(19742)]}
        if endpoint.startswith("/v1/tournaments/"):
            return {"next": None, "data": []}
        return {"data": {"markets": [_market_v1(19742)]}}

    @pytest.mark.parametrize(
        ("query", "tournaments_read"),
        [
            ("bengals eagles", ["27"]),  # the league lists the game: nothing else to read
            ("eagles", ["27", "28", "29"]),  # one team can also be in props and futures
            ("bengals cowboys", ["27", "28", "29"]),  # not listed by the league
        ],
    )
    @patch("sports_skills.prophetx._connector._request")
    def test_a_game_the_league_lists_is_not_looked_for_in_its_side_tournaments(self, mock_request, query, tournaments_read):
        mock_request.side_effect = self._league_with_props
        result = search_markets({"params": {"sport": "nfl", "query": query}})
        assert result["status"] is True
        assert result["data"]["count"] == (0 if "cowboys" in query else 1)
        read = [c.args[0].split("/")[3] for c in mock_request.call_args_list if c.args[0].endswith("/events")]
        assert read == tournaments_read

    @pytest.mark.parametrize("query, count", [("bengals eagles", 1), ("bengals cowboys", 0)])
    @patch("sports_skills.prophetx._connector._request")
    def test_games_only_reads_the_league_and_nothing_else(self, mock_request, query, count):
        mock_request.side_effect = lambda endpoint, **kw: (
            {"next": None, "data": [_event(19742)]} if endpoint == "/v1/tournaments/31/events" else {"data": {"markets": [_market_v1(19742)]}}
        )
        result = search_markets({"params": {"sport": "nfl", "query": query, "games_only": True}})
        assert result["status"] is True
        assert result["data"]["count"] == count
        assert [m["tournament"] for m in result["data"]["markets"]] == ["NFL"] * count
        read = list(dict.fromkeys(c.args[0] for c in mock_request.call_args_list))  # a repeat comes from the cache
        assert read == ["/v1/tournaments/31/events", "/v1/events/19742/markets"][: 1 + count]

    @pytest.mark.parametrize("known", [{"error": True, "message": "HTTP 404"}, {"next": None, "data": [{**_event(1), "tournament": {"id": 31, "name": "Snooker"}}]}])
    @patch("sports_skills.prophetx._connector._request")
    def test_games_only_looks_the_league_up_when_its_known_id_is_not_it(self, mock_request, known):
        mock_request.side_effect = lambda endpoint, params=None, ttl=60: (
            known if endpoint == "/v1/tournaments/31/events" else self._league_with_props(endpoint, params, ttl)
        )
        result = search_markets({"params": {"sport": "nfl", "query": "bengals eagles", "games_only": True}})
        assert result["data"]["count"] == 1
        read = list(dict.fromkeys(c.args[0] for c in mock_request.call_args_list))
        assert read == ["/v1/tournaments/31/events", "/v1/tournaments", "/v1/tournaments/27/events", "/v1/events/19742/markets"]

    @patch("sports_skills.prophetx._connector._request")
    def test_games_only_looks_the_league_up_when_its_known_id_lists_nothing(self, mock_request):
        # A remembered id that has gone stale answers with no events, which is not "no games".
        mock_request.side_effect = lambda endpoint, params=None, ttl=60: (
            {"next": None, "data": []} if endpoint == "/v1/tournaments/31/events" else self._league_with_props(endpoint, params, ttl)
        )
        result = search_markets({"params": {"sport": "nfl", "query": "bengals eagles", "games_only": True}})
        assert result["status"] is True
        assert result["data"]["count"] == 1
        read = list(dict.fromkeys(c.args[0] for c in mock_request.call_args_list))
        assert read == ["/v1/tournaments/31/events", "/v1/tournaments", "/v1/tournaments/27/events", "/v1/events/19742/markets"]

    @patch("sports_skills.prophetx._connector._request")
    def test_a_failed_market_read_is_an_error_not_an_event_without_markets(self, mock_request):
        mock_request.side_effect = lambda endpoint, params=None, ttl=60: (
            {"error": True, "status_code": 503, "message": "HTTP 503"}
            if endpoint.endswith("/markets")
            else self._league_with_props(endpoint, params, ttl)
        )
        result = search_markets({"params": {"sport": "nfl", "query": "bengals eagles"}})
        assert result["status"] is False
        assert "503" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_markets_found_beside_a_failed_read_are_flagged_incomplete(self, mock_request):
        def answer(endpoint, params=None, ttl=60):
            if endpoint == "/v1/tournaments/27/events":
                return {"next": None, "data": [_event(19742), _event(19743)]}
            if endpoint == "/v1/events/19743/markets":
                return {"error": True, "status_code": 503, "message": "HTTP 503"}
            return self._league_with_props(endpoint, params, ttl)

        mock_request.side_effect = answer
        result = search_markets({"params": {"sport": "nfl", "query": "bengals eagles"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1
        assert [w["event_id"] for w in result["data"]["warnings"]] == [19743]
        assert "incomplete" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_league_event_reads_that_all_fail_are_an_error_not_no_matching_events(self, mock_request):
        mock_request.side_effect = lambda endpoint, params=None, ttl=60: (
            {"error": True, "message": "read timed out"}
            if endpoint.endswith("/events")
            else self._league_with_props(endpoint, params, ttl)
        )
        result = search_markets({"params": {"sport": "nfl", "query": "bengals eagles", "games_only": True}})
        assert result["status"] is False
        assert "timed out" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_a_side_tournament_that_fails_is_flagged_beside_the_events_read(self, mock_request):
        mock_request.side_effect = lambda endpoint, params=None, ttl=60: (
            {"error": True, "message": "read timed out"}
            if endpoint == "/v1/tournaments/28/events"
            else self._league_with_props(endpoint, params, ttl)
        )
        result = search_markets({"params": {"sport": "nfl", "query": "bengals cowboys"}})
        assert result["status"] is True
        assert result["data"]["count"] == 0
        assert [w["tournament_id"] for w in result["data"]["warnings"]] == [28]
        assert "incomplete" in result["message"]

    @patch("sports_skills.prophetx._connector._request")
    def test_side_tournaments_are_reread_less_often_than_the_league(self, mock_request):
        mock_request.side_effect = self._league_with_props
        search_markets({"params": {"sport": "nfl", "query": "bengals cowboys"}})
        kept = {c.args[0].split("/")[3]: c.kwargs["ttl"] for c in mock_request.call_args_list if c.args[0].endswith("/events")}
        assert kept == {"27": 60, "28": 600, "29": 600}
        mock_request.reset_mock()
        search_markets({"params": {"sport": "american-football", "query": "bengals cowboys"}})  # a whole sport has no side tournaments
        assert {c.kwargs["ttl"] for c in mock_request.call_args_list if c.args[0].endswith("/events")} == {60}

    @patch("sports_skills.prophetx._connector._request")
    def test_the_tournament_list_is_kept_for_an_hour(self, mock_request):
        mock_request.side_effect = self._league_with_props
        search_markets({"params": {"sport": "nfl", "query": "eagles"}})
        assert mock_request.call_args_list[0].kwargs["ttl"] == 3600

    @pytest.mark.parametrize(
        ("alias", "kept"),
        [
            ("mls", ["Major League Soccer"]),
            ("ucl", ["UEFA Champions League"]),
            ("seriea", ["Serie A"]),
            ("worldcup", ["World Cup"]),
            ("bundesliga", ["Bundesliga"]),
            ("epl", ["Premier League"]),
        ],
    )
    @patch("sports_skills.prophetx._connector._request")
    def test_league_hint_matches_the_tournament_name_from_its_start(self, mock_request, alias, kept):
        names = [
            "Major League Soccer",
            "UEFA Champions League",
            "Serie A",
            "Brazilian Serie A",
            "World Cup",
            "Club World Cup",
            "Bundesliga",
            "2. Bundesliga",
            "Premier League",
            "Egyptian Premier League",
        ]
        mock_request.return_value = _tournaments_page(
            [_tournament(i, name, 1, "Soccer") for i, name in enumerate(names)], None
        )
        tournaments, err = _connector._scan_tournaments(alias)
        assert err is None
        assert [t["name"] for t in tournaments] == kept

    @patch("sports_skills.prophetx._connector._request")
    def test_sports_config_groups_by_sport(self, mock_request):
        mock_request.return_value = _tournaments_page(
            [
                _tournament(27, "NFL", 16, "American Football"),
                _tournament(1, "Premier League", 1, "Soccer"),
                _tournament(2, "La Liga", 1, "Soccer"),
            ],
            None,
        )
        result = get_sports_config({"params": {}})
        assert result["status"] is True
        codes = {s["sport"] for s in result["data"]["sports"]}
        assert {"american-football", "soccer"} <= codes
        soccer = next(s for s in result["data"]["sports"] if s["sport"] == "soccer")
        assert len(soccer["tournaments"]) == 2
        assert result["data"]["aliases"]["nfl"] == "american-football"


# ============================================================
# Opt-in live smoke test (bounded; never runs in CI by default)
# ============================================================


@pytest.mark.skipif(
    not os.getenv("PROPHETX_LIVE_SMOKE"),
    reason="live smoke is opt-in: set PROPHETX_LIVE_SMOKE=1",
)
class TestLiveSmoke:
    def test_tournaments_events_markets_chain(self):
        tournaments = get_tournaments({"params": {"limit": 10}})
        assert tournaments["status"] is True
        assert tournaments["data"]["count"] > 0

        from sports_skills.prophetx._connector import get_events

        first_events = None
        for tournament in tournaments["data"]["tournaments"]:
            events = get_events({"params": {"tournament_id": tournament["id"], "limit": 5}})
            assert events["status"] is True
            if events["data"]["count"]:
                first_events = events
                break
        assert first_events is not None, "no tournament with events found in first page"

        event_id = first_events["data"]["events"][0]["id"]
        markets = get_markets({"params": {"event_id": event_id}})
        assert markets["status"] is True
        assert isinstance(markets["data"]["markets"], list)


def _paging(fail):
    """A league whose later pages fail: ``fail`` is 'directory' (page 2 of the tournament list),
    'events' (page 2 of the NFL event list) or 'today' (NFL events fail beside NFL Props)."""
    outage = {"error": True, "message": "HTTP 503", "status_code": 503}

    def answer(endpoint, params=None, ttl=60):
        if params and params.get("next"):
            return outage
        if endpoint == "/v1/tournaments":
            if fail == "directory":
                return _tournaments_page([_tournament(40, "MLB", 1, "Baseball")], 2)
            return _tournaments_page(
                [_tournament(31, "NFL", 16, "American Football"), _tournament(32, "NFL Props", 16, "American Football")],
                None,
            )
        if endpoint.endswith("/events"):
            if fail == "events":
                return {"data": [_event(1)], "next": "p2"}
            if fail == "today" and "/31/" in endpoint:
                return outage
            return {"data": [], "next": None}
        return {"data": {"markets": []}}

    return answer


@patch("sports_skills.prophetx._connector._request")
def test_a_failed_later_event_page_is_flagged_not_taken_as_the_end_of_the_list(mock_request):
    # The league's page one answered and page two failed: what was read is kept, but the game may be on page two.
    mock_request.side_effect = _paging("events")
    result = search_markets({"params": {"sport": "nfl", "query": "Cowboys", "games_only": True}})
    assert result["status"] is True
    assert "events_page" in [w["stage"] for w in result["data"]["warnings"]]
    assert "503" in str(result["data"]["warnings"])
    assert "incomplete" in result["message"]


@pytest.mark.parametrize("read", ["search", "today"])
@patch("sports_skills.prophetx._connector._request")
def test_a_directory_whose_only_answer_is_another_league_is_an_error(mock_request, read):
    # Page one lists only MLB and page two fails: nothing was read for the NFL, so there is no answer.
    mock_request.side_effect = _paging("directory")
    if read == "search":
        result = search_markets({"params": {"sport": "nfl", "query": "Cowboys", "games_only": True}})
    else:
        result = get_todays_events({"params": {"sport": "nfl"}})
    assert result["status"] is False
    assert [w["stage"] for w in result["data"]["warnings"]] == ["tournaments_page"]
    assert "503" in result["message"]


@pytest.mark.parametrize("endpoint", ["/v1/tournaments", "/v1/tournaments/31/events"])
@patch("sports_skills.prophetx._connector._request")
def test_a_later_page_of_an_unexpected_shape_is_flagged(mock_request, endpoint):
    first = _paging("events")

    def answer(path, params=None, ttl=60):
        if params and params.get("next"):
            return {"unexpected": True}
        if path == "/v1/tournaments" == endpoint:
            return _tournaments_page([_tournament(31, "NFL", 16, "American Football")], 2)
        return first(path, params, ttl)

    mock_request.side_effect = answer
    warnings = []
    if endpoint == "/v1/tournaments":
        rows, _, err = _connector._fetch_tournaments_paged(400, warnings=warnings)
    else:
        rows, err = _connector._fetch_events_paged(31, 200, warnings=warnings)
    assert err is None and len(rows) == 1
    assert len(warnings) == 1 and "schema drift" in warnings[0]["message"]


@patch("sports_skills.prophetx._connector._request")
def test_todays_events_flags_a_tournament_that_failed_beside_one_that_answered(mock_request):
    mock_request.side_effect = _paging("today")
    result = get_todays_events({"params": {"sport": "nfl"}})
    assert result["status"] is True
    assert [(w["stage"], w["tournament_id"]) for w in result["data"]["warnings"]] == [("tournament_events", 31)]
    assert "incomplete" in result["message"]


@patch("sports_skills.prophetx._connector._request")
def test_get_events_flags_a_failed_later_page(mock_request):
    mock_request.side_effect = _paging("events")
    result = _connector.get_events({"params": {"tournament_id": 31}})
    assert result["status"] is True
    assert result["data"]["count"] == 1
    assert [w["stage"] for w in result["data"]["warnings"]] == ["events_page"]
    assert "incomplete" in result["message"]


@patch("sports_skills.prophetx._connector._request")
def test_a_null_row_in_an_events_page_is_skipped_not_a_crash(mock_request):
    mock_request.return_value = {"data": [{"id": str(i)} for i in range(3)] + [None, "row"]}
    from sports_skills.prophetx._connector import get_events

    result = get_events({"params": {"tournament_id": 1}})
    assert result["status"] is True and result["data"]["count"] == 3
    assert [w["stage"] for w in result["data"]["warnings"]] == ["events_rows"]
    assert "2 row(s)" in result["data"]["warnings"][0]["message"]
