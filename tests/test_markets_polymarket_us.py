"""Polymarket US as a separate venue in markets.compare_odds / compare_market_url."""

import copy
from unittest.mock import patch

import pytest

from sports_skills.markets._connector import _game_identity, _parse_market_url, compare_market_url

# Captured at import, before conftest stubs the lookup for each test.
from sports_skills.markets._connector import _lookup_poly_us_event as REAL_LOOKUP
from tests.test_market_evidence import NFL_SUMMARY, POLY_GAME_MARKET, POLY_US_EVENT, POLY_US_SLUG, _compare


def _us(**market_changes):
    event = copy.deepcopy(POLY_US_EVENT)
    event["moneyline_markets"][0].update(market_changes)
    return event


def _us_quotes(result, side):
    return [q for q in result["data"]["side_prices"][side]["quotes"] if q["venue"] == "polymarket_us"]


class TestCompareOddsLeg:
    def test_confirmed_us_moneyline_prices_both_teams(self):
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET], us=POLY_US_EVENT)
        data = result["data"]
        assert data["sources"]["polymarket_us"] == {"outcome": "ok", "detail": "", "count": 1}
        assert data["sources"]["polymarket"]["outcome"] == "ok"
        # Giants (away) are the long side, Rams (home) the mirrored short side. Each at what a buyer pays.
        assert [(q["implied_probability"], q["outcome_id"]) for q in _us_quotes(result, "away")] == [(0.28, "long")]
        assert [(q["implied_probability"], q["outcome_id"]) for q in _us_quotes(result, "home")] == [(0.74, "short")]
        assert all(
            q["market_id"] == POLY_US_SLUG and q["price_kind"] == "book_ask" and q["execution_guaranteed"] is False
            for side in ("home", "away")
            for q in _us_quotes(result, side)
        )
        assert data["polymarket_us_markets"] == POLY_US_EVENT["moneyline_markets"]
        assert data["arbitrage_check"] is None

    def test_not_attempted_without_an_admitted_global_moneyline(self):
        with patch("sports_skills.markets._connector._lookup_poly_us_event") as lookup:
            result = _compare(NFL_SUMMARY)
        lookup.assert_not_called()
        assert "polymarket_us" not in result["data"]["sources"]
        assert result["data"]["polymarket_us_markets"] == []

    def test_lookup_uses_the_admitted_global_market_slug(self):
        with patch("sports_skills.polymarket.resolve_us_market") as resolve:
            resolve.return_value = {"status": True, "data": {"matched": True, "us_event": POLY_US_EVENT}}
            assert REAL_LOOKUP("nfl-nyg-la-2026-09-22") == (POLY_US_EVENT, "", "")
        resolve.assert_called_once_with(market_slug="nfl-nyg-la-2026-09-22")

    def test_no_confirmed_match_is_empty_and_an_outage_is_an_error(self):
        lookup = REAL_LOOKUP
        with patch("sports_skills.polymarket.resolve_us_market") as resolve:
            resolve.return_value = {"status": True, "data": {"matched": False, "reason": "no US event shares the slug"}}
            assert lookup("s") == (None, "empty", "no US event shares the slug")
            resolve.return_value = {"status": False, "message": "HTTP 503"}
            assert lookup("s") == (None, "error", "Polymarket US lookup failed: HTTP 503")
            resolve.side_effect = RuntimeError("boom")
            assert lookup("s")[1] == "error"

    def test_unmatched_lookup_is_reported_without_touching_the_global_leg(self):
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET])
        assert result["data"]["sources"]["polymarket_us"]["outcome"] == "empty"
        assert result["data"]["sources"]["polymarket"]["outcome"] == "ok"
        assert _us_quotes(result, "home") == _us_quotes(result, "away") == []

    @pytest.mark.parametrize(
        "event, reason",
        [
            (dict(POLY_US_EVENT, slug="nfl-nyg-la-2026-12-21"), "dated 2026-12-21"),
            (dict(POLY_US_EVENT, game_start_time="2026-09-23T17:00:00Z"), "scheduled start"),
            (dict(POLY_US_EVENT, status="closed"), "is closed"),
            (_us(status="closed"), "no open moneyline"),
            (_us(sides=POLY_US_EVENT["moneyline_markets"][0]["sides"][:1]), "not a two-way"),
        ],
    )
    def test_a_different_or_closed_game_is_refused(self, event, reason):
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET], us=event)
        report = result["data"]["sources"]["polymarket_us"]
        assert report["outcome"] == "unmatched"
        assert reason in report["detail"]
        assert _us_quotes(result, "home") == _us_quotes(result, "away") == []

    def test_wrong_teams_are_refused(self):
        sides = copy.deepcopy(POLY_US_EVENT["moneyline_markets"][0]["sides"])
        sides[0].update(name="Chiefs", team="Kansas City Chiefs")
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET], us=_us(sides=sides))
        assert result["data"]["sources"]["polymarket_us"]["outcome"] == "unmatched"
        assert _us_quotes(result, "away") == []

    def test_two_open_moneylines_are_ambiguous(self):
        event = copy.deepcopy(POLY_US_EVENT)
        event["moneyline_markets"].append(dict(event["moneyline_markets"][0], slug="aec-other"))
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET], us=event)
        assert "Ambiguous" in result["data"]["sources"]["polymarket_us"]["detail"]
        assert _us_quotes(result, "home") == []

    @pytest.mark.parametrize("quote", [{"mid": None, "ask": None}, {"mid": None}, {"ask": 0}, {"ask": 1}, {"ask": 1.2}])
    def test_a_side_without_a_two_sided_quote_is_refused(self, quote):
        sides = copy.deepcopy(POLY_US_EVENT["moneyline_markets"][0]["sides"])
        sides[1].update(quote)
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET], us=_us(sides=sides))
        assert "no two-sided quote" in result["data"]["sources"]["polymarket_us"]["detail"]
        # Never half a market: the priced side is dropped too.
        assert _us_quotes(result, "away") == _us_quotes(result, "home") == []


class TestUrlParsing:
    def test_event_link_is_accepted_and_canonicalized(self):
        ref, reason = _parse_market_url("https://www.polymarket.us/event/nba-lal-no-2026-12-02/?utm_source=x")
        assert reason == ""
        assert ref == {
            "venue": "polymarket_us",
            "sport": "nba",
            "date": "2026-12-02",
            "url": "https://polymarket.us/event/nba-lal-no-2026-12-02",
            "event_slug": "nba-lal-no-2026-12-02",
        }

    @pytest.mark.parametrize(
        "url, reason",
        [
            ("https://polymarket.us/market/aec-nba-lal-no-2026-12-02", "Unsupported URL"),
            ("https://polymarket.us/event/nba-lal-no-2026-12-02/aec-nba-lal-no-2026-12-02", "Unsupported URL"),
            ("https://polymarket.us/event/nfl-champ-2027-02-14-w", "Unsupported Polymarket US event"),
            ("https://polymarket.us/event/ucl-rma-bay-2026-12-02", "Unsupported Polymarket US event"),
            ("https://polymarket.us/event/nba-lal-no-2026-02-31", "invalid date"),
            ("https://polymarket.us:8443/event/nba-lal-no-2026-12-02", "Unsupported URL"),
            ("http://polymarket.us/event/nba-lal-no-2026-12-02", "Unsupported URL"),
        ],
    )
    def test_anything_but_a_single_game_event_is_refused(self, url, reason):
        ref, message = _parse_market_url(url)
        assert ref is None
        assert reason in message


def _raw_us_event(**changes):
    event = {
        "id": 9001,
        "slug": "nfl-nyg-la-2026-09-22",
        "title": "Giants vs. Rams",
        "gameId": 1234,
        "startTime": "2026-09-22T00:15:00Z",
        "active": True,
        "closed": False,
        "markets": [
            {
                "id": 77,
                "slug": POLY_US_SLUG,
                "question": "Giants vs. Rams",
                "marketType": "moneyline",
                "sportsMarketType": "football_team_full_game_winner",
                "active": True,
                "closed": False,
                "bestBidQuote": {"value": "0.26"},
                "bestAskQuote": {"value": "0.28"},
                "marketSides": [
                    {"long": True, "description": "Giants", "team": {"name": "New York Giants"}},
                    {"long": False, "description": "Rams", "team": {"name": "Los Angeles Rams"}},
                ],
            },
            {"id": 78, "slug": "tsc-nfl-nyg-la-2026-09-22-44pt5", "marketType": "totals", "active": True},
        ],
    }
    event.update(changes)
    return event


class TestCompareMarketUrl:
    URL = "https://polymarket.us/event/nfl-nyg-la-2026-09-22"

    def _run(self, events, compare_data=None):
        captured = {}

        def fake_compare(request):
            captured.update(request["params"])
            return {"status": True, "data": dict(compare_data or {}), "message": "ok"}

        with (
            patch("sports_skills.polymarket._connector._us_events", return_value=(events, None)) as us_events,
            patch("sports_skills.markets._connector._resolve_espn_game", return_value=("401872947", "")) as espn,
            patch("sports_skills.markets._connector.compare_odds", side_effect=fake_compare),
        ):
            result = compare_market_url({"params": {"url": self.URL}})
        return result, captured, us_events, espn

    def test_the_pasted_us_market_is_handed_to_the_comparison(self):
        result, params, us_events, espn = self._run(
            [_raw_us_event()], {"polymarket_us_markets": [{"slug": POLY_US_SLUG}]}
        )
        assert result["status"] is True
        us_events.assert_called_once_with({"slug": "nfl-nyg-la-2026-09-22", "limit": 5})
        assert params["sport"] == "nfl" and params["event_id"] == "401872947"
        assert params["_polymarket_us_event"]["slug"] == "nfl-nyg-la-2026-09-22"
        source = result["data"]["source_market"]
        assert source["venue"] == "polymarket_us"
        assert source["market_slug"] == POLY_US_SLUG
        assert source["outcomes"] == ["Giants", "Rams"]
        assert source["in_downstream_search"] is True
        assert "_us_event" not in source
        # The ESPN game is checked against the US market's own teams and kickoff.
        check = espn.call_args.args[2]
        assert check(_game_identity(NFL_SUMMARY)) == ""
        other = copy.deepcopy(NFL_SUMMARY)
        away = next(c for c in other["competitors"] if c["home_away"] == "away")
        away["team"].update(name="Kansas City Chiefs", abbreviation="KC")
        assert check(_game_identity(other)) != ""

    def test_missing_from_the_comparison_is_flagged(self):
        result, *_ = self._run([_raw_us_event()], {"polymarket_us_markets": []})
        assert result["data"]["source_market"]["in_downstream_search"] is False
        assert any("polymarket_us" in w and "not returned" in w for w in result["data"]["warnings"])

    @pytest.mark.parametrize(
        "events, reason",
        [
            ([], "has no event"),
            ([_raw_us_event(slug="nfl-nyg-la-2026-09-23")], "has no event"),
            ([_raw_us_event(closed=True)], "is closed"),
            ([_raw_us_event(markets=[])], "no open moneyline"),
        ],
    )
    def test_unusable_us_events_are_refused(self, events, reason):
        result, params, *_ = self._run(events)
        assert result["status"] is False
        assert reason in result["message"]
        assert params == {}

    def test_gateway_failure_is_an_error(self):
        with patch(
            "sports_skills.polymarket._connector._us_events",
            return_value=(None, {"error": True, "message": "HTTP 502"}),
        ):
            result = compare_market_url({"params": {"url": self.URL}})
        assert result["status"] is False
        assert "HTTP 502" in result["message"]
