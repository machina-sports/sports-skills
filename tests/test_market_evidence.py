"""Market evidence regressions: executable prices, ESPN odds, identity, sources.

Every fixture here is a minimal, source-faithful slice of a real public payload
(ESPN summary pickcenter, ESPN team news, Kalshi order book, Polymarket game
market). Network boundaries are mocked; nothing here places or prices an order.
"""

import copy
from unittest.mock import MagicMock, patch

import pytest

from sports_skills.markets._connector import (
    _executable_ask,
    _game_identity,
    _kalshi_ticker_identity,
    _kalshi_yes_ask,
    _normalized_espn_odds,
    _poly_buy_prices,
    _poly_market_identity,
    _search_polymarket,
    _team_nickname,
    compare_odds,
    evaluate_market,
)
from sports_skills.nfl._connector import _normalize_game_summary
from sports_skills.nfl._connector import get_news as _get_news

# ============================================================
# Source-faithful fixtures
# ============================================================

# Trimmed from the public ESPN summary for NYG @ LAR (event 401872947):
# header identity + the single DraftKings pickcenter entry.
RAW_NFL_SUMMARY = {
    "header": {
        "id": "401872947",
        "competitions": [
            {
                "id": "401872947",
                "date": "2026-09-22T00:15Z",
                "competitors": [
                    {
                        "id": "14",
                        "homeAway": "home",
                        "score": "0",
                        "team": {
                            "id": "14",
                            "location": "Los Angeles",
                            "name": "Rams",
                            "abbreviation": "LAR",
                            "displayName": "Los Angeles Rams",
                        },
                    },
                    {
                        "id": "19",
                        "homeAway": "away",
                        "score": "0",
                        "team": {
                            "id": "19",
                            "location": "New York",
                            "name": "Giants",
                            "abbreviation": "NYG",
                            "displayName": "New York Giants",
                        },
                    },
                ],
                "status": {"type": {"name": "STATUS_SCHEDULED", "shortDetail": "9/21 - 8:15 PM EDT"}},
            }
        ],
    },
    "pickcenter": [
        {
            "provider": {"id": "100", "name": "Draft Kings", "priority": 1},
            "details": "LAR -6.5",
            "overUnder": 47.5,
            "spread": -6.5,
            "awayTeamOdds": {"favorite": False, "underdog": True, "moneyLine": 240, "teamId": "19"},
            "homeTeamOdds": {"favorite": True, "underdog": False, "moneyLine": -298, "teamId": "14"},
            "moneyline": {
                "displayName": "Moneyline",
                "home": {"close": {"odds": "-298"}, "open": {"odds": "-375"}},
                "away": {"close": {"odds": "+240"}, "open": {"odds": "+295"}},
            },
        }
    ],
}

NFL_SUMMARY = _normalize_game_summary(RAW_NFL_SUMMARY)

# Real normalized Kalshi book shape: dollar-string [price, size] levels, both
# sides quoted as BIDS. A yes ask of 0.27 is the complement of the 0.73 no bid.
KALSHI_BOOK = {"yes_dollars": [["0.2600", "100"]], "no_dollars": [["0.7300", "100"]]}

KALSHI_AWAY_TICKER = "KXNFLGAME-26SEP21NYGLAR-NYG"
KALSHI_HOME_TICKER = "KXNFLGAME-26SEP21NYGLAR-LAR"

POLY_GAME_MARKET = {
    "source": "polymarket",
    "market_id": "5320",
    "title": "Giants vs. Rams",
    "slug": "nfl-nyg-la-2026-09-22",
    "end_date": "2026-09-22T00:15:00Z",
    "sports_market_type": "moneyline",
    "outcomes": [
        {"token_id": "111", "outcome": "Giants", "price": 0.265},
        {"token_id": "222", "outcome": "Rams", "price": 0.735},
    ],
}


POLY_US_SLUG = "aec-nfl-nyg-la-2026-09-22"

# Normalized Polymarket US event (polymarket.resolve_us_market's us_event).
POLY_US_EVENT = {
    "id": "9001",
    "slug": "nfl-nyg-la-2026-09-22",
    "title": "Giants vs. Rams",
    "game_id": 1234,
    "game_start_time": "2026-09-22T00:15:00Z",
    "status": "active",
    "url": "https://polymarket.us/event/nfl-nyg-la-2026-09-22",
    "market_count": 1,
    "moneyline_markets": [
        {
            "id": "77",
            "slug": POLY_US_SLUG,
            "question": "Giants vs. Rams",
            "market_type": "moneyline",
            "sports_market_type": "football_team_full_game_winner",
            "status": "active",
            "price_source": "catalog",
            "outcomes": ["Giants", "Rams"],
            "sides": [
                {"name": "Giants", "team": "New York Giants", "side": "long", "bid": 0.26, "ask": 0.28, "mid": 0.27},
                {"name": "Rams", "team": "Los Angeles Rams", "side": "short", "bid": 0.72, "ask": 0.74, "mid": 0.73},
            ],
        }
    ],
}


def _kalshi_book_response(ticker=KALSHI_AWAY_TICKER, book=None):
    return {
        "status": True,
        "data": {"ticker": ticker, "orderbook": KALSHI_BOOK if book is None else book},
    }


def _sport_module(summary=None):
    mod = MagicMock()
    mod.get_game_summary.return_value = {"status": True, "data": summary or NFL_SUMMARY}
    return mod


# ============================================================
# Fix 2 — ESPN odds contract
# ============================================================


class TestEspnOddsContract:
    def test_nfl_summary_emits_normalized_moneyline_odds(self):
        odds = NFL_SUMMARY["odds"]
        assert odds["home_odds"] == -298
        assert odds["away_odds"] == 240
        assert odds["provider"] == "Draft Kings"
        assert odds["line"] == "close"
        # ESPN publishes no capture timestamp for pickcenter; never invent one.
        assert odds["captured_at"] is None

    def test_nfl_summary_keeps_existing_fields_and_adds_start_time(self):
        assert set(NFL_SUMMARY) >= {"game_info", "competitors", "boxscore", "scoring_plays", "leaders"}
        assert NFL_SUMMARY["game_info"]["start_time"] == "2026-09-22T00:15Z"
        assert [c["home_away"] for c in NFL_SUMMARY["competitors"]] == ["home", "away"]

    def test_sides_are_never_stitched_across_bookmakers(self):
        from sports_skills._espn_base import normalize_summary_odds

        summary = {
            "pickcenter": [
                {
                    "provider": {"id": "38", "name": "Caesars", "priority": 2},
                    "homeTeamOdds": {"moneyLine": -310},
                    "awayTeamOdds": {},
                },
                {
                    "provider": {"id": "100", "name": "Draft Kings", "priority": 1},
                    "homeTeamOdds": {"moneyLine": -298},
                    "awayTeamOdds": {"moneyLine": 240},
                },
            ]
        }
        odds = normalize_summary_odds(summary)
        assert odds["provider"] == "Draft Kings"
        assert (odds["home_odds"], odds["away_odds"]) == (-298, 240)

    def test_open_lines_only_are_labeled_open(self):
        from sports_skills._espn_base import normalize_summary_odds

        summary = {
            "pickcenter": [
                {
                    "provider": {"id": "100", "name": "Draft Kings", "priority": 1},
                    "moneyline": {"home": {"open": {"odds": "-375"}}, "away": {"open": {"odds": "+295"}}},
                }
            ]
        }
        odds = normalize_summary_odds(summary)
        assert odds["line"] == "open"
        assert (odds["home_odds"], odds["away_odds"]) == (-375, 295)

    def test_missing_or_incomplete_odds_return_none(self):
        from sports_skills._espn_base import normalize_summary_odds

        assert normalize_summary_odds({}) is None
        assert normalize_summary_odds({"pickcenter": []}) is None
        assert (
            normalize_summary_odds(
                {"pickcenter": [{"provider": {"name": "Draft Kings"}, "homeTeamOdds": {"moneyLine": -298}}]}
            )
            is None
        )

    def test_markets_accepts_every_sport_odds_shape(self):
        # NFL summary shape (this patch), scoreboard normalize_odds shape
        # (other sports), and the legacy flat shape callers already pass.
        assert _normalized_espn_odds(NFL_SUMMARY)["home_odds"] == -298
        scoreboard_shape = {"odds": {"provider": "DraftKings", "moneyline": {"home": "-298", "away": "+240"}}}
        normalized = _normalized_espn_odds(scoreboard_shape)
        assert (normalized["home_odds"], normalized["away_odds"]) == (-298, 240)
        flat = _normalized_espn_odds({"odds": {"home_odds": -150, "away_odds": 130}})
        assert (flat["home_odds"], flat["away_odds"]) == (-150, 130)
        assert _normalized_espn_odds({"odds": {}}) is None


# ============================================================
# Fix 1 — executable prices, correct side, fee-aware evaluation
# ============================================================


class TestExecutableAsk:
    def test_yes_ask_is_the_complement_of_the_best_no_bid(self):
        ask, reason = _kalshi_yes_ask(KALSHI_BOOK)
        assert reason == ""
        assert ask == {"ask": 0.27, "depth": 100.0}

    def test_legacy_integer_cent_levels_are_read(self):
        ask, reason = _kalshi_yes_ask({"yes": [[26, 100]], "no": [[73, 100]]})
        assert reason == ""
        assert ask["ask"] == 0.27

    def test_deepest_no_bid_is_not_mistaken_for_the_touch(self):
        ask, _ = _kalshi_yes_ask({"no_dollars": [["0.7000", "500"], ["0.7300", "100"]]})
        assert ask["ask"] == 0.27
        assert ask["depth"] == 100.0

    def test_missing_ask_side_fails_closed(self):
        ask, reason = _kalshi_yes_ask({"yes_dollars": [["0.2600", "100"]]})
        assert ask is None
        assert "no ask" in reason.lower() or "no bid" in reason.lower()

    def test_zero_depth_fails_closed(self):
        ask, reason = _kalshi_yes_ask({"no_dollars": [["0.7300", "0"]]})
        assert ask is None
        assert "depth" in reason.lower()

    def test_non_finite_levels_fail_closed(self):
        for bad in ("NaN", "Infinity", "-1"):
            ask, reason = _kalshi_yes_ask({"no_dollars": [[bad, "100"]]})
            assert ask is None, bad
            assert reason

    def test_polymarket_ask_comes_from_the_book_not_the_price_endpoint(self):
        with patch("sports_skills.polymarket") as poly:
            poly.get_order_book.return_value = {
                "status": True,
                "data": {
                    "token_id": "111",
                    "bids": [{"price": 0.26, "size": 900.0}],
                    "asks": [{"price": 0.27, "size": 450.0}],
                    "best_bid": 0.26,
                    "best_ask": 0.27,
                },
            }
            ask, reason = _executable_ask("polymarket", "111")
        assert reason == ""
        assert ask["ask"] == 0.27
        assert ask["depth"] == 450.0
        assert ask["source"] == "orderbook"

    def test_polymarket_empty_book_fails_closed(self):
        with patch("sports_skills.polymarket") as poly:
            poly.get_order_book.return_value = {
                "status": True,
                "data": {"token_id": "111", "bids": [], "asks": [], "best_bid": 0, "best_ask": 0},
            }
            ask, reason = _executable_ask("polymarket", "111")
        assert ask is None
        assert reason


class TestEvaluateMarketPricing:
    def _evaluate(self, params, book=None, ticker=KALSHI_AWAY_TICKER, summary=None):
        with (
            patch("sports_skills.markets._connector._load_sport_module") as load,
            patch("sports_skills.kalshi") as kalshi,
        ):
            load.return_value = _sport_module(summary)
            kalshi.get_market_orderbook.return_value = _kalshi_book_response(ticker, book)
            request = {"sport": "nfl", "event_id": "401872947"}
            request.update(params)
            return evaluate_market({"params": request})

    def test_away_side_prices_the_away_ticker_at_ask_plus_fee(self):
        result = self._evaluate({"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.005})
        assert result["status"] is True, result["message"]
        assert result["data"]["side"] == "away"
        assert result["data"]["team"] == "New York Giants"
        assert result["data"]["market"]["ask"] == 0.27
        assert result["data"]["effective_cost"] == pytest.approx(0.275)
        assert result["data"]["fee"]["known"] is True
        edge = result["data"]["evaluation"]["edge"]
        assert edge["market_prob"] == pytest.approx(0.275)
        assert edge["fair_prob"] == pytest.approx(0.282030, abs=1e-5)
        assert edge["recommendation"] == "bet"

    def test_home_side_prices_the_home_ticker(self):
        result = self._evaluate(
            {"kalshi_ticker": KALSHI_HOME_TICKER, "outcome": 0, "fee_per_contract": 0.0},
            ticker=KALSHI_HOME_TICKER,
        )
        assert result["status"] is True, result["message"]
        assert result["data"]["side"] == "home"
        assert result["data"]["team"] == "Los Angeles Rams"
        assert result["data"]["evaluation"]["edge"]["fair_prob"] == pytest.approx(0.717970, abs=1e-5)

    def test_reversed_competitor_order_still_maps_home_and_away(self):
        reversed_summary = dict(NFL_SUMMARY, competitors=list(reversed(NFL_SUMMARY["competitors"])))
        result = self._evaluate(
            {"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.005},
            summary=reversed_summary,
        )
        assert result["status"] is True, result["message"]
        assert result["data"]["team"] == "New York Giants"

    def test_fee_can_flip_a_gross_positive_edge_negative(self):
        gross = self._evaluate({"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.0})
        net = self._evaluate({"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.02})
        assert gross["data"]["evaluation"]["edge"]["edge"] > 0
        assert net["data"]["evaluation"]["edge"]["edge"] < 0
        assert net["data"]["evaluation"]["recommendation"] == "no bet"

    def test_unknown_fee_refuses_the_numeric_evaluation(self):
        result = self._evaluate({"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1})
        assert result["status"] is True
        assert result["data"]["evaluation"] is None
        assert result["data"]["fee"]["known"] is False
        assert result["data"]["effective_cost"] is None
        # The executable reference price is still reported, honestly labelled.
        assert result["data"]["market"]["ask"] == 0.27
        assert "fee_per_contract" in result["message"]

    def test_explicit_outcome_zero_is_distinguishable_from_absent(self):
        explicit = self._evaluate(
            {"kalshi_ticker": KALSHI_HOME_TICKER, "outcome": 0, "fee_per_contract": 0.0},
            ticker=KALSHI_HOME_TICKER,
        )
        absent = self._evaluate(
            {"kalshi_ticker": KALSHI_HOME_TICKER, "fee_per_contract": 0.0}, ticker=KALSHI_HOME_TICKER
        )
        assert explicit["data"]["outcome_explicit"] is True
        assert absent["data"]["outcome_explicit"] is False
        assert explicit["data"]["side"] == absent["data"]["side"] == "home"

    def test_missing_ask_refuses_rather_than_falling_back(self):
        result = self._evaluate(
            {"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.0},
            book={"yes_dollars": [["0.2600", "100"]]},
        )
        assert result["status"] is False
        assert "ask" in result["message"].lower()

    def test_zero_depth_refuses(self):
        result = self._evaluate(
            {"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.0},
            book={"no_dollars": [["0.7300", "0"]]},
        )
        assert result["status"] is False
        assert "depth" in result["message"].lower()

    def test_fee_pushing_cost_to_or_past_one_refuses(self):
        result = self._evaluate({"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.8})
        assert result["data"]["evaluation"] is None
        assert "cost" in result["message"].lower()

    def test_missing_espn_odds_still_refuses(self):
        stripped = dict(NFL_SUMMARY, odds=None)
        result = self._evaluate(
            {"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1, "fee_per_contract": 0.0},
            summary=stripped,
        )
        assert result["status"] is False


# ============================================================
# Fix 3 — cross-venue discovery + identity
# ============================================================


class TestIdentity:
    identity = None

    def setup_method(self):
        self.identity = _game_identity(NFL_SUMMARY)

    def test_matchup_query_uses_mascots_both_venues_title_games_by(self):
        assert _team_nickname({"name": "Los Angeles Rams"}) == "Rams"
        assert _team_nickname({"name": "New York Giants"}) == "Giants"

    def test_identity_carries_both_venue_dates(self):
        # Kalshi dates a game by its US venue day, Polymarket by the UTC day.
        assert self.identity["dates"] == {"2026-09-21", "2026-09-22"}
        assert self.identity["home"]["abbreviation"] == "LAR"
        assert self.identity["away"]["abbreviation"] == "NYG"

    def test_kalshi_ticker_for_the_selected_side_validates(self):
        assert _kalshi_ticker_identity(KALSHI_AWAY_TICKER, "nfl", self.identity, "away") == ""
        assert _kalshi_ticker_identity(KALSHI_HOME_TICKER, "nfl", self.identity, "home") == ""

    def test_wrong_team_ticker_is_refused(self):
        reason = _kalshi_ticker_identity(KALSHI_HOME_TICKER, "nfl", self.identity, "away")
        assert "NYG" in reason

    def test_derivative_market_ticker_is_refused(self):
        reason = _kalshi_ticker_identity("KXNFLH1-26SEP21NYGLAR-NYG", "nfl", self.identity, "away")
        assert "full-game" in reason.lower()

    def test_repeat_matchup_on_the_wrong_day_is_refused(self):
        reason = _kalshi_ticker_identity("KXNFLGAME-26SEP28NYGLAR-NYG", "nfl", self.identity, "away")
        assert "2026-09-28" in reason

    def test_unrelated_matchup_is_refused(self):
        reason = _kalshi_ticker_identity("KXNFLGAME-26SEP21NYGLAC-NYG", "nfl", self.identity, "away")
        assert reason

    def test_polymarket_full_game_moneyline_validates(self):
        assert _poly_market_identity(POLY_GAME_MARKET, self.identity, "away") == ""

    def test_polymarket_first_half_is_not_the_full_game(self):
        first_half = dict(POLY_GAME_MARKET, slug="nfl-nyg-la-2026-09-22-1h", title="Giants vs. Rams 1st Half")
        reason = _poly_market_identity(first_half, self.identity, "away")
        assert "full-game" in reason.lower()

    def test_polymarket_spread_and_total_are_refused(self):
        for market_type in ("spreads", "totals"):
            reason = _poly_market_identity(
                dict(POLY_GAME_MARKET, sports_market_type=market_type), self.identity, "away"
            )
            assert "moneyline" in reason.lower()

    def test_polymarket_same_city_other_team_is_refused(self):
        chargers = dict(
            POLY_GAME_MARKET,
            slug="nfl-nyg-lac-2026-09-22",
            title="Giants vs. Chargers",
            outcomes=[
                {"token_id": "331", "outcome": "Giants", "price": 0.46},
                {"token_id": "332", "outcome": "Chargers", "price": 0.54},
            ],
        )
        assert _poly_market_identity(chargers, self.identity, "away") != ""

    def test_polymarket_wrong_day_repeat_matchup_is_refused(self):
        wrong_day = dict(POLY_GAME_MARKET, slug="nfl-nyg-la-2026-12-14")
        reason = _poly_market_identity(wrong_day, self.identity, "away")
        assert "2026-12-14" in reason


class TestDiscovery:
    def _evaluate(self, params, poly_markets):
        with (
            patch("sports_skills.markets._connector._load_sport_module") as load,
            patch("sports_skills.markets._connector._search_polymarket") as search,
            patch("sports_skills.polymarket") as poly,
        ):
            load.return_value = _sport_module()
            search.return_value = poly_markets
            poly.get_order_book.return_value = {
                "status": True,
                "data": {"asks": [{"price": 0.27, "size": 400.0}], "best_ask": 0.27},
            }
            request = {"sport": "nfl", "event_id": "401872947", "fee_per_contract": 0.0}
            request.update(params)
            result = evaluate_market({"params": request})
            return result, search

    def test_explicit_token_resolves_through_the_validated_market(self):
        result, search = self._evaluate({"token_id": "111", "outcome": 1}, [POLY_GAME_MARKET])
        assert result["status"] is True, result["message"]
        assert result["data"]["market"]["venue"] == "polymarket"
        assert result["data"]["market"]["identifier"] == "111"
        # Discovery is bounded: one mascot-pair query, not one per team.
        assert search.call_count == 1
        assert search.call_args[0][0] == "Giants Rams"

    def test_token_naming_the_other_side_is_refused(self):
        result, _ = self._evaluate({"token_id": "222", "outcome": 1}, [POLY_GAME_MARKET])
        assert result["status"] is False
        assert "222" in result["message"]

    def test_token_absent_from_every_validated_market_is_refused(self):
        result, _ = self._evaluate({"token_id": "999", "outcome": 1}, [POLY_GAME_MARKET])
        assert result["status"] is False

    def test_derivative_candidates_are_never_selected(self):
        first_half = dict(POLY_GAME_MARKET, market_id="5321", slug="nfl-nyg-la-2026-09-22-1h")
        spread = dict(POLY_GAME_MARKET, market_id="5322", sports_market_type="spreads")
        result, _ = self._evaluate({"outcome": 1}, [first_half, spread, POLY_GAME_MARKET])
        assert result["status"] is True, result["message"]
        assert result["data"]["market"]["identifier"] == "111"

    def test_two_ambiguous_full_game_candidates_are_refused(self):
        twin = dict(POLY_GAME_MARKET, market_id="5399")
        result, _ = self._evaluate({"outcome": 1}, [POLY_GAME_MARKET, twin])
        assert result["status"] is False
        assert "ambiguous" in result["message"].lower()

    def test_no_candidate_reports_unmatched_without_inventing_a_price(self):
        result, _ = self._evaluate({"outcome": 1}, [])
        assert result["data"]["evaluation"] is None
        assert result["data"]["sources"]["polymarket"]["outcome"] in ("empty", "unmatched")
        assert result["data"]["market"] is None


# ============================================================
# Fix 5 — NFL team news
# ============================================================

TEAM_CATEGORY_RAMS = {
    "id": 1583,
    "type": "team",
    "uid": "s:20~l:28~t:14",
    "description": "Los Angeles Rams",
    "sportId": 28,
    "teamId": 14,
    "team": {"id": 14, "description": "Los Angeles Rams", "abbreviation": "LAR"},
}
TEAM_CATEGORY_GIANTS = {
    "id": 2884,
    "type": "team",
    "uid": "s:20~l:28~t:19",
    "description": "New York Giants",
    "sportId": 28,
    "teamId": 19,
    "team": {"id": 19, "description": "New York Giants", "abbreviation": "NYG"},
}
# A topic category whose `id` collides with a team ID — never a team match.
TOPIC_CATEGORY = {"id": 14, "type": "topic", "description": "news - nfl", "sportId": 0, "topicId": 121}

NEWS_PAYLOAD = {
    "header": "NFL News",
    "articles": [
        {
            "id": 49995686,
            "headline": "NFL Week 3 betting: Odds, lines and totals for every game",
            "description": "A look at the odds for every NFL game in Week 3.",
            "published": "2026-09-21T16:51:40Z",
            "type": "Story",
            "categories": [TEAM_CATEGORY_RAMS, TEAM_CATEGORY_GIANTS, TOPIC_CATEGORY],
            "links": {"web": {"href": "https://www.espn.com/nfl/story/_/id/49995686"}},
        },
        {
            "id": 49995700,
            "headline": "Giants name their Week 4 starter",
            "description": "",
            "published": "2026-09-21T18:00:00Z",
            "type": "Story",
            "categories": [TEAM_CATEGORY_GIANTS],
            "links": {"web": {"href": "https://www.espn.com/nfl/story/_/id/49995700"}},
        },
        {
            "id": 49995711,
            "headline": "Rams mentioned in a headline about the Rams",
            "description": "",
            "published": "2026-09-21T19:00:00Z",
            "type": "Story",
            "categories": [TOPIC_CATEGORY],
            "links": {"web": {"href": "https://www.espn.com/nfl/story/_/id/49995711"}},
        },
    ],
}


class TestNflTeamNews:
    def _news(self, payload, team_id=None):
        with patch("sports_skills.nfl._connector.espn_request") as request:
            request.return_value = payload
            params = {"team_id": team_id} if team_id is not None else {}
            return _get_news({"params": params}), request

    def test_team_news_uses_the_league_news_endpoint_with_a_team_filter(self):
        _, request = self._news(NEWS_PAYLOAD, team_id=14)
        args, kwargs = request.call_args
        assert args[1] == "news"
        assert (kwargs.get("params") or (args[2] if len(args) > 2 else {})) == {"team": "14"}

    def test_requested_team_is_validated_through_category_tags(self):
        result, _ = self._news(NEWS_PAYLOAD, team_id=14)
        headlines = [a["headline"] for a in result["articles"]]
        assert "NFL Week 3 betting: Odds, lines and totals for every game" in headlines
        # Headline substrings are not tags: this Rams story carries no team tag.
        assert "Rams mentioned in a headline about the Rams" not in headlines
        # A Giants-only story is not Rams news.
        assert "Giants name their Week 4 starter" not in headlines
        assert result["count"] == len(result["articles"]) == 1

    def test_string_and_int_team_ids_agree(self):
        as_int, _ = self._news(NEWS_PAYLOAD, team_id=19)
        as_str, _ = self._news(NEWS_PAYLOAD, team_id="19")
        assert [a["headline"] for a in as_int["articles"]] == [a["headline"] for a in as_str["articles"]]
        assert as_int["count"] == 2

    def test_topic_category_id_is_not_a_team_id(self):
        # Only the topic-tagged article would match if `id` were read as teamId.
        result, _ = self._news({"articles": [NEWS_PAYLOAD["articles"][2]]}, team_id=14)
        assert result["articles"] == []
        assert result["count"] == 0

    def test_malformed_empty_object_is_an_error_not_zero_matches(self):
        result, _ = self._news({}, team_id=14)
        assert result.get("error") is True
        assert "articles" in result["message"]

    def test_non_list_articles_is_an_error(self):
        result, _ = self._news({"articles": {"0": {}}}, team_id=14)
        assert result.get("error") is True

    def test_genuinely_empty_article_list_is_a_success(self):
        result, _ = self._news({"articles": []}, team_id=14)
        assert result.get("error") is not True
        assert result["count"] == 0
        assert result["total_articles"] == 0

    def test_transport_failure_is_surfaced(self):
        result, _ = self._news({"error": True, "status_code": 503, "message": "ESPN unavailable"})
        assert result.get("error") is True
        assert result["status_code"] == 503

    def test_league_news_is_unfiltered(self):
        result, request = self._news(NEWS_PAYLOAD)
        assert result["count"] == 3
        assert request.call_args[0][1] == "news"


# ============================================================
# Fix 6 — partial-source outcomes
# ============================================================


def _compare(summary, kalshi=None, poly=None, prophetx=None, novig=None, us=None):
    us_lookup = (us, "", "") if us else (None, "empty", "No confirmed Polymarket US market for this game")
    with (
        patch("sports_skills.markets._connector._lookup_poly_us_event", return_value=us_lookup),
        patch("sports_skills.markets._connector._load_sport_module") as load,
        patch("sports_skills.markets._connector._search_kalshi") as k,
        patch("sports_skills.markets._connector._search_polymarket") as p,
        patch("sports_skills.markets._connector._search_prophetx") as px,
        patch("sports_skills.markets._connector._search_novig") as nv,
    ):
        load.return_value = _sport_module(summary)
        for mock, value in ((k, kalshi), (p, poly), (px, prophetx), (nv, novig)):
            if isinstance(value, Exception):
                mock.side_effect = value
            else:
                mock.return_value = value or []
        return compare_odds({"params": {"sport": "nfl", "event_id": "401872947"}})


class TestPartialSources:
    def test_independent_provider_failure_is_reported_as_error_not_empty(self):
        result = _compare(NFL_SUMMARY, kalshi=RuntimeError("kalshi 503"), poly=[POLY_GAME_MARKET])
        sources = result["data"]["sources"]
        assert sources["kalshi"]["outcome"] == "error"
        assert "503" in sources["kalshi"]["detail"]
        assert sources["polymarket"]["outcome"] == "ok"
        assert sources["prophetx"]["outcome"] == "empty"
        assert result["status"] is True

    def test_espn_odds_absent_is_distinct_from_matchup_missing(self):
        result = _compare(dict(NFL_SUMMARY, odds=None), poly=[POLY_GAME_MARKET])
        assert result["data"]["sources"]["espn"]["outcome"] == "empty"
        assert result["data"]["home_team"] == "Los Angeles Rams"

        with_odds = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET])
        assert with_odds["data"]["sources"]["espn"]["outcome"] == "ok"

    def test_successful_search_with_rejected_identity_is_unmatched(self):
        unrelated = dict(
            POLY_GAME_MARKET,
            outcomes=[
                {"token_id": "441", "outcome": "Chiefs", "price": 0.5},
                {"token_id": "442", "outcome": "Bills", "price": 0.5},
            ],
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), poly=[unrelated])
        assert result["data"]["sources"]["polymarket"]["outcome"] == "unmatched"

    def test_all_unusable_comparison_fails(self):
        result = _compare(dict(NFL_SUMMARY, odds=None))
        assert result["status"] is False
        assert result["data"]["completeness"]["usable_sources"] == []

    def test_partial_useful_response_still_succeeds(self):
        result = _compare(NFL_SUMMARY, kalshi=RuntimeError("boom"), poly=RuntimeError("boom"))
        assert result["status"] is True
        assert result["data"]["completeness"]["usable_sources"] == ["espn"]
        assert result["data"]["completeness"]["complete"] is False

    def test_reference_prices_never_become_an_arbitrage_check(self):
        result = _compare(NFL_SUMMARY, poly=[POLY_GAME_MARKET])
        assert result["data"]["arbitrage_check"] is None
        assert result["data"]["ranking_status"] == "insufficient_evidence"
        assert result["data"]["price_basis"] == "reference"
        assert "executable" in result["data"]["price_basis_note"].lower()

    def test_no_zero_price_is_invented_for_a_missing_field(self):
        priceless = dict(
            POLY_GAME_MARKET,
            outcomes=[
                {"token_id": "111", "outcome": "Giants"},
                {"token_id": "222", "outcome": "Rams"},
            ],
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), poly=[priceless])
        assert result["data"]["arbitrage_check"] is None
        assert result["status"] is False


# ============================================================
# Review blockers — cross-venue admission, date identity, null shapes
# ============================================================

# The same matchup, a different meeting of it: NYG @ LAR again in December.
POLY_WRONG_DATE_MARKET = dict(
    POLY_GAME_MARKET,
    market_id="5911",
    slug="nfl-nyg-la-2026-12-22",
    outcomes=[
        {"token_id": "911", "outcome": "Giants", "price": 0.1},
        {"token_id": "922", "outcome": "Rams", "price": 0.9},
    ],
)

# Real ProphetX shape: one event carries the full-game Moneyline alongside
# period derivatives that share the "moneyline" type.
PROPHETX_FULL_GAME_MARKET = {
    "market_key": "1700008786:219",
    "title": "Moneyline",
    "type": "moneyline",
    "total_stake": 234043.45,
    "selections_available": True,
    "outcomes": [
        {"outcome": "Los Angeles Rams -275", "odds_american": -275, "implied_probability": 0.7333},
        {"outcome": "New York Giants +270", "odds_american": 270, "implied_probability": 0.2703},
    ],
}
PROPHETX_FIRST_HALF_MARKET = {
    "market_key": "1700008786:64",
    "title": "First Half Moneyline",
    "type": "moneyline",
    "total_stake": 15646.79,
    "selections_available": True,
    "outcomes": [
        {"outcome": "Los Angeles Rams -205", "odds_american": -205, "implied_probability": 0.6721},
        {"outcome": "New York Giants +190", "odds_american": 190, "implied_probability": 0.3448},
    ],
}


# `_search_novig` shape: a priced two-way MONEY book, outcomes labelled by abbreviation.
NOVIG_GAME_EVENT = {
    "source": "novig",
    "event_id": "01a0f000-0000-7000-8000-000000000001",
    "title": "New York Giants @ Los Angeles Rams",
    "scheduled": "2026-09-22T00:15:00Z",
    "league": "NFL",
    "markets": [
        {
            "market_id": "01a0f000-0000-7000-8000-000000000002",
            "title": "LAR",
            "type": "MONEY",
            "priced": True,
            "outcomes": [
                {"outcome": "LAR", "best_bid": 0.72, "derived_ask": 0.74},
                {"outcome": "NYG", "best_bid": 0.26, "derived_ask": 0.28},
            ],
        }
    ],
}


def _prophetx_event(markets, scheduled="2026-09-22T00:15:00Z"):
    event = {
        "source": "prophetx",
        "event_id": 1700008786,
        "title": "New York Giants at Los Angeles Rams",
        "tournament": "NFL",
        "markets": list(markets),
    }
    if scheduled is not None:
        event["scheduled"] = scheduled
    return event


# Real Kalshi shape: one dated event, one market per team, prices in cents.
def _kalshi_event(event_ticker="KXNFLGAME-26SEP21NYGLAR", markets=None):
    return {
        "source": "kalshi",
        "event_ticker": event_ticker,
        "title": "NY Giants vs LA Rams",
        "status": "active",
        "markets": [
            {"ticker": f"{event_ticker}-LAR", "title": "Los Angeles R wins", "yes_price": 73, "no_price": 26},
            {"ticker": f"{event_ticker}-NYG", "title": "New York G wins", "yes_price": 26, "no_price": 73},
        ]
        if markets is None
        else markets,
    }


def _quotes(result, side):
    """(venue, implied probability) for each admitted quote on one side, in order."""
    return [(q["venue"], q["implied_probability"]) for q in result["data"]["side_prices"][side]["quotes"]]


def _dateless_summary(start_time=""):
    return dict(NFL_SUMMARY, game_info=dict(NFL_SUMMARY["game_info"], start_time=start_time))


class TestSidePrices:
    """Admitted per-side reference quotes, exposed for direct comparison."""

    def test_each_side_lists_admitted_venues_without_ranking_them(self):
        result = _compare(NFL_SUMMARY, kalshi=[_kalshi_event()], poly=[POLY_GAME_MARKET], novig=[NOVIG_GAME_EVENT])
        home = result["data"]["side_prices"]["home"]
        away = result["data"]["side_prices"]["away"]
        assert home["team"] == "Los Angeles Rams"
        assert away["team"] == "New York Giants"
        assert [q["venue"] for q in home["quotes"]] == ["espn", "polymarket", "novig", "kalshi"]
        assert [q["implied_probability"] for q in home["quotes"][1:]] == [0.735, 0.74, 0.73]
        assert [q["implied_probability"] for q in away["quotes"][1:]] == [0.265, 0.28, 0.26]
        assert all(q["price_basis"] == "reference" and q["execution_guaranteed"] is False for q in home["quotes"])
        # Listed, not ranked: no lowest quote and no pooled arbitrage.
        assert home["lowest_reference"] is None
        assert away["lowest_reference"] is None
        assert result["data"]["arbitrage_check"] is None
        assert result["data"]["ranking_status"] == "insufficient_evidence"
        # Existing payloads are untouched.
        assert result["data"]["polymarket_markets"] == [POLY_GAME_MARKET]

    def test_rejected_wrong_game_market_is_excluded(self):
        result = _compare(NFL_SUMMARY, poly=[POLY_WRONG_DATE_MARKET])
        for side in ("home", "away"):
            assert [q["venue"] for q in result["data"]["side_prices"][side]["quotes"]] == ["espn"]

    def test_side_without_quotes_has_null_lowest(self):
        result = _compare(dict(NFL_SUMMARY, odds=None))
        assert result["data"]["side_prices"]["home"] == {
            "team": "Los Angeles Rams",
            "quotes": [],
            "lowest_reference": None,
        }

    def test_equal_quotes_are_both_kept_in_gathering_order(self):
        # Polymarket and Kalshi both price the Rams at 0.73: both are listed
        # (polymarket before kalshi), and neither is picked as "lowest".
        poly = dict(
            POLY_GAME_MARKET,
            outcomes=[
                {"token_id": "111", "outcome": "Giants", "price": 0.27},
                {"token_id": "222", "outcome": "Rams", "price": 0.73},
            ],
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()], poly=[poly])
        assert _quotes(result, "home") == [("polymarket", 0.73), ("kalshi", 0.73)]
        assert result["data"]["side_prices"]["home"]["lowest_reference"] is None


class TestPolymarketDateAdmission:
    """A December meeting of this matchup is not this September game."""

    def test_wrong_date_moneyline_never_prices_this_game(self):
        result = _compare(NFL_SUMMARY, poly=[POLY_WRONG_DATE_MARKET])
        assert result["data"]["sources"]["polymarket"]["outcome"] == "unmatched"
        assert "polymarket" not in result["data"]["completeness"]["usable_sources"]
        # 0.1 for the Giants in December never prices this September game.
        assert _venues(result, "home") == _venues(result, "away") == ["espn"]
        assert result["data"]["arbitrage_check"] is None

    def test_wrong_date_moneyline_is_still_reported_as_raw_discovery(self):
        result = _compare(NFL_SUMMARY, poly=[POLY_WRONG_DATE_MARKET])
        assert result["data"]["polymarket_markets"] == [POLY_WRONG_DATE_MARKET]

    def test_derivative_polymarket_markets_never_price_this_game(self):
        spread = dict(POLY_GAME_MARKET, market_id="5322", sports_market_type="spreads")
        first_half = dict(POLY_GAME_MARKET, market_id="5321", slug="nfl-nyg-la-2026-09-22-1h")
        result = _compare(dict(NFL_SUMMARY, odds=None), poly=[spread, first_half])
        assert result["data"]["sources"]["polymarket"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []

    def test_the_validated_moneyline_still_prices_this_game(self):
        result = _compare(dict(NFL_SUMMARY, odds=None), poly=[POLY_GAME_MARKET])
        assert result["data"]["sources"]["polymarket"]["outcome"] == "ok"
        assert _quotes(result, "home") == [("polymarket", 0.735)]
        assert _quotes(result, "away") == [("polymarket", 0.265)]

    def test_a_dateless_espn_summary_admits_no_market(self):
        result = _compare(_dateless_summary(), poly=[POLY_GAME_MARKET])
        assert result["data"]["sources"]["polymarket"]["outcome"] == "unmatched"
        assert "start time" in result["data"]["sources"]["polymarket"]["detail"].lower()


class TestProphetXDerivativeAdmission:
    """Only the exact full-game Moneyline of a date-compatible event."""

    def test_first_half_moneyline_is_never_the_game_moneyline(self):
        event = _prophetx_event([PROPHETX_FIRST_HALF_MARKET])
        result = _compare(dict(NFL_SUMMARY, odds=None), prophetx=[event])
        assert result["data"]["sources"]["prophetx"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []

    def test_the_full_game_moneyline_is_not_shadowed_by_a_derivative(self):
        event = _prophetx_event([PROPHETX_FIRST_HALF_MARKET, PROPHETX_FULL_GAME_MARKET])
        result = _compare(dict(NFL_SUMMARY, odds=None), prophetx=[event])
        assert result["data"]["sources"]["prophetx"]["outcome"] == "ok"
        # The full-game prices, not the first-half 0.6721 / 0.3448.
        assert _quotes(result, "home") == [("prophetx", 0.7333)]
        assert _quotes(result, "away") == [("prophetx", 0.2703)]

    def test_a_december_prophetx_event_is_not_this_game(self):
        event = _prophetx_event([PROPHETX_FULL_GAME_MARKET], scheduled="2026-12-22T01:15:00Z")
        result = _compare(dict(NFL_SUMMARY, odds=None), prophetx=[event])
        assert result["data"]["sources"]["prophetx"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []

    @pytest.mark.parametrize("scheduled", [None, "", "not-a-timestamp"])
    def test_an_undated_prophetx_event_cannot_be_matched(self, scheduled):
        event = _prophetx_event([PROPHETX_FULL_GAME_MARKET], scheduled=scheduled)
        result = _compare(dict(NFL_SUMMARY, odds=None), prophetx=[event])
        assert result["data"]["sources"]["prophetx"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []


class TestKalshiReferenceLegs:
    """Kalshi's validated pair is a reference price, and it does get compared."""

    def test_both_validated_sides_join_the_comparison(self):
        result = _compare(NFL_SUMMARY, kalshi=[_kalshi_event()])
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert "kalshi" in result["data"]["completeness"]["usable_sources"]
        assert _venues(result, "home") == _venues(result, "away") == ["espn", "kalshi"]
        home_kalshi = result["data"]["side_prices"]["home"]["quotes"][1]
        assert home_kalshi["contract_id"] == KALSHI_HOME_TICKER

    def test_cent_prices_are_normalized_to_probabilities(self):
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()])
        assert _quotes(result, "home") == [("kalshi", pytest.approx(0.73))]
        assert _quotes(result, "away") == [("kalshi", pytest.approx(0.26))]

    def test_dollar_shaped_prices_are_read_as_probabilities_too(self):
        dollars = _kalshi_event(
            markets=[
                {"ticker": "KXNFLGAME-26SEP21NYGLAR-LAR", "yes_price": 0.73},
                {"ticker": "KXNFLGAME-26SEP21NYGLAR-NYG", "yes_price": 0.26},
            ]
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[dollars])
        assert _quotes(result, "home") == [("kalshi", pytest.approx(0.73))]
        assert _quotes(result, "away") == [("kalshi", pytest.approx(0.26))]

    def test_a_bid_of_part_of_a_cent_is_not_a_probability_of_that_size(self):
        """0.6 cents is 0.6%, not 60%: a record that says its unit is cents is read in cents."""
        long_shot = _kalshi_event(
            markets=[
                {"ticker": "KXNFLGAME-26SEP21NYGLAR-LAR", "yes_price": 99},
                {"ticker": "KXNFLGAME-26SEP21NYGLAR-NYG", "yes_price": 0.6},
            ],
        ) | {"price_unit": "cents"}
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[long_shot])
        assert _quotes(result, "away") == []

    def test_kalshi_only_is_a_usable_complete_comparison(self):
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()])
        assert result["status"] is True
        assert result["data"]["completeness"]["usable_sources"] == ["kalshi"]

    def test_all_venues_together_stay_usable(self):
        result = _compare(
            NFL_SUMMARY,
            kalshi=[_kalshi_event()],
            poly=[POLY_GAME_MARKET],
            prophetx=[_prophetx_event([PROPHETX_FULL_GAME_MARKET])],
            novig=[NOVIG_GAME_EVENT],
            us=POLY_US_EVENT,
        )
        assert result["data"]["completeness"]["complete"] is True
        assert sorted(result["data"]["completeness"]["usable_sources"]) == [
            "espn",
            "kalshi",
            "novig",
            "polymarket",
            "polymarket_us",
            "prophetx",
        ]

    def test_a_december_kalshi_event_is_not_this_game(self):
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event("KXNFLGAME-26DEC21NYGLAR")])
        assert result["data"]["sources"]["kalshi"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []

    def test_one_validated_side_is_not_half_a_market(self):
        one_side = _kalshi_event(markets=[{"ticker": "KXNFLGAME-26SEP21NYGLAR-LAR", "yes_price": 73}])
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[one_side])
        assert result["data"]["sources"]["kalshi"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []

    @pytest.mark.parametrize("price", [0, 100, None, "73", -5])
    def test_unusable_cent_prices_are_skipped(self, price):
        broken = _kalshi_event(
            markets=[
                {"ticker": "KXNFLGAME-26SEP21NYGLAR-LAR", "yes_price": price},
                {"ticker": "KXNFLGAME-26SEP21NYGLAR-NYG", "yes_price": 26},
            ]
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[broken])
        assert result["data"]["sources"]["kalshi"]["outcome"] == "unmatched"
        assert _quotes(result, "home") == _quotes(result, "away") == []

    def test_every_compared_price_is_labelled_a_reference(self):
        result = _compare(NFL_SUMMARY, kalshi=[_kalshi_event()], poly=[POLY_GAME_MARKET])
        assert result["data"]["price_basis"] == "reference"
        assert "executable" in result["data"]["price_basis_note"].lower()
        assert all(
            q["price_basis"] == "reference" and q["execution_guaranteed"] is False
            for side in ("home", "away")
            for q in result["data"]["side_prices"][side]["quotes"]
        )
        assert result["data"]["arbitrage_check"] is None
        assert result["data"]["ranking_status"] == "insufficient_evidence"


# ============================================================
# Unique venue match — one game, one market per venue, never pooled
# ============================================================

# Both dates validate for a 00:15 UTC kickoff (US venue day / UTC day), so a
# second Kalshi event dated the UTC day is an equally "qualifying" candidate.
KALSHI_UTC_DAY_EVENT = "KXNFLGAME-26SEP22NYGLAR"


def _venues(result, side):
    return [q["venue"] for q in result["data"]["side_prices"][side]["quotes"]]


def _venue_quote_count(result, venue):
    return {side: _venues(result, side).count(venue) for side in ("home", "away")}


class TestKalshiUniqueMatch:
    """Two qualifying Kalshi events, or two tickers for one side, are not one market."""

    def test_two_distinct_qualifying_events_are_refused_not_pooled(self):
        other = _kalshi_event(
            KALSHI_UTC_DAY_EVENT,
            markets=[
                {"ticker": f"{KALSHI_UTC_DAY_EVENT}-LAR", "yes_price": 60},
                {"ticker": f"{KALSHI_UTC_DAY_EVENT}-NYG", "yes_price": 20},
            ],
        )
        result = _compare(NFL_SUMMARY, kalshi=[_kalshi_event(), other], poly=[POLY_GAME_MARKET])
        kalshi = result["data"]["sources"]["kalshi"]
        assert kalshi["outcome"] == "unmatched"
        assert "kalshi" not in result["data"]["completeness"]["usable_sources"]
        assert _venue_quote_count(result, "kalshi") == {"home": 0, "away": 0}
        # Diagnostics name both candidates rather than a silent drop.
        assert "ambiguous" in kalshi["detail"].lower()
        assert "KXNFLGAME-26SEP21NYGLAR" in kalshi["detail"]
        assert KALSHI_UTC_DAY_EVENT in kalshi["detail"]
        # Neither event's legs (0.73/0.26 or 0.60/0.20) price a side.
        assert _quotes(result, "home")[1:] == [("polymarket", 0.735)]
        assert _quotes(result, "away")[1:] == [("polymarket", 0.265)]
        assert result["data"]["arbitrage_check"] is None
        # The valid other venue and ESPN survive, and raw discovery is kept.
        assert result["data"]["sources"]["polymarket"]["outcome"] == "ok"
        assert result["data"]["sources"]["espn"]["outcome"] == "ok"
        assert _venues(result, "home") == ["espn", "polymarket"]
        assert _venues(result, "away") == ["espn", "polymarket"]
        assert len(result["data"]["kalshi_markets"]) == 2
        assert result["status"] is True

    def test_two_distinct_tickers_for_one_side_are_refused_not_overwritten(self):
        stray = f"{KALSHI_UTC_DAY_EVENT}-NYG"
        event = _kalshi_event(
            markets=[
                {"ticker": KALSHI_HOME_TICKER, "yes_price": 73},
                {"ticker": KALSHI_AWAY_TICKER, "yes_price": 26},
                {"ticker": stray, "yes_price": 20},
            ]
        )
        result = _compare(NFL_SUMMARY, kalshi=[event], poly=[POLY_GAME_MARKET])
        kalshi = result["data"]["sources"]["kalshi"]
        assert kalshi["outcome"] == "unmatched"
        assert _venue_quote_count(result, "kalshi") == {"home": 0, "away": 0}
        assert KALSHI_AWAY_TICKER in kalshi["detail"]
        assert stray in kalshi["detail"]
        assert result["data"]["sources"]["polymarket"]["outcome"] == "ok"
        assert result["status"] is True

    def test_identical_repeated_event_copies_count_once(self):
        event = _kalshi_event()
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[event, copy.deepcopy(event)])
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert _quotes(result, "home") == [("kalshi", 0.73)]
        assert _quotes(result, "away") == [("kalshi", 0.26)]

    def test_identical_repeated_ticker_within_one_event_counts_once(self):
        markets = _kalshi_event()["markets"]
        event = _kalshi_event(markets=markets + copy.deepcopy(markets))
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[event])
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert _venue_quote_count(result, "kalshi") == {"home": 1, "away": 1}


PROPHETX_OTHER_EVENT_ID = 1700008799


def _prophetx_moneyline(market_key, home_american, away_american):
    def prob(american):
        return round(100 / (american + 100), 4) if american > 0 else round(-american / (-american + 100), 4)

    return {
        "market_key": market_key,
        "title": "Moneyline",
        "type": "moneyline",
        "total_stake": 1000.0,
        "selections_available": True,
        "outcomes": [
            {
                "outcome": f"Los Angeles Rams {home_american:+d}",
                "odds_american": home_american,
                "implied_probability": prob(home_american),
            },
            {
                "outcome": f"New York Giants {away_american:+d}",
                "odds_american": away_american,
                "implied_probability": prob(away_american),
            },
        ],
    }


class TestProphetXUniqueMatch:
    """Two qualifying ProphetX events, or two full-game Moneylines, are not one market."""

    def test_two_distinct_qualifying_events_are_refused_not_pooled(self):
        first = _prophetx_event([PROPHETX_FULL_GAME_MARKET])
        second = dict(
            _prophetx_event([_prophetx_moneyline(f"{PROPHETX_OTHER_EVENT_ID}:219", 100, 150)]),
            event_id=PROPHETX_OTHER_EVENT_ID,
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()], prophetx=[first, second])
        prophetx = result["data"]["sources"]["prophetx"]
        assert prophetx["outcome"] == "unmatched"
        assert "prophetx" not in result["data"]["completeness"]["usable_sources"]
        assert _venue_quote_count(result, "prophetx") == {"home": 0, "away": 0}
        assert "ambiguous" in prophetx["detail"].lower()
        assert "1700008786" in prophetx["detail"]
        assert str(PROPHETX_OTHER_EVENT_ID) in prophetx["detail"]
        # Kalshi's valid pair is unaffected.
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert _quotes(result, "home") == [("kalshi", 0.73)]
        assert _quotes(result, "away") == [("kalshi", 0.26)]
        assert len(result["data"]["prophetx_markets"]) == 2
        assert result["status"] is True

    def test_two_distinct_full_game_moneylines_in_one_event_are_refused(self):
        twin = _prophetx_moneyline("1700008786:220", 100, 150)
        event = _prophetx_event([PROPHETX_FULL_GAME_MARKET, twin])
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()], prophetx=[event])
        prophetx = result["data"]["sources"]["prophetx"]
        assert prophetx["outcome"] == "unmatched"
        assert _venue_quote_count(result, "prophetx") == {"home": 0, "away": 0}
        assert "1700008786:219" in prophetx["detail"]
        assert "1700008786:220" in prophetx["detail"]
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert result["status"] is True

    def test_identical_repeated_event_copies_count_once(self):
        event = _prophetx_event([PROPHETX_FULL_GAME_MARKET])
        result = _compare(dict(NFL_SUMMARY, odds=None), prophetx=[event, copy.deepcopy(event)])
        assert result["data"]["sources"]["prophetx"]["outcome"] == "ok"
        assert _quotes(result, "home") == [("prophetx", 0.7333)]
        assert _quotes(result, "away") == [("prophetx", 0.2703)]

    def test_identical_repeated_market_within_one_event_counts_once(self):
        event = _prophetx_event([PROPHETX_FULL_GAME_MARKET, copy.deepcopy(PROPHETX_FULL_GAME_MARKET)])
        result = _compare(dict(NFL_SUMMARY, odds=None), prophetx=[event])
        assert result["data"]["sources"]["prophetx"]["outcome"] == "ok"
        assert _venue_quote_count(result, "prophetx") == {"home": 1, "away": 1}

    def test_unidentified_events_with_identical_unkeyed_moneylines_are_not_deduplicated(self):
        # Neither event ID nor market key is present, so matching prices and
        # kickoff cannot prove the two separately returned events are one
        # market — they may be two games. Refuse rather than collapse them.
        unkeyed = {k: v for k, v in PROPHETX_FULL_GAME_MARKET.items() if k != "market_key"}
        first = {k: v for k, v in _prophetx_event([unkeyed]).items() if k != "event_id"}
        second = copy.deepcopy(first)
        assert "event_id" not in first and "market_key" not in first["markets"][0]
        assert first == second and first is not second
        assert first["scheduled"] == "2026-09-22T00:15:00Z"

        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()], prophetx=[first, second])
        prophetx = result["data"]["sources"]["prophetx"]
        assert prophetx["outcome"] == "unmatched"
        assert "ambiguous" in prophetx["detail"].lower()
        assert "prophetx" not in result["data"]["completeness"]["usable_sources"]
        assert _venue_quote_count(result, "prophetx") == {"home": 0, "away": 0}
        # The valid Kalshi peer still prices the game, and raw discovery is kept.
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert _quotes(result, "home") == [("kalshi", 0.73)]
        assert _quotes(result, "away") == [("kalshi", 0.26)]
        assert len(result["data"]["prophetx_markets"]) == 2
        assert result["status"] is True


class TestExistingVenueAmbiguityGuards:
    """Polymarket, Novig and Gemini already refuse two candidates; keep it so."""

    def test_two_distinct_polymarket_moneylines_are_refused(self):
        twin = dict(
            POLY_GAME_MARKET,
            market_id="5399",
            outcomes=[
                {"token_id": "991", "outcome": "Giants", "price": 0.2},
                {"token_id": "992", "outcome": "Rams", "price": 0.6},
            ],
        )
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()], poly=[POLY_GAME_MARKET, twin])
        assert result["data"]["sources"]["polymarket"]["outcome"] == "unmatched"
        assert result["data"]["sources"]["polymarket"]["detail"]
        assert _venue_quote_count(result, "polymarket") == {"home": 0, "away": 0}
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"

    def test_two_distinct_novig_games_are_refused(self):
        twin = copy.deepcopy(NOVIG_GAME_EVENT)
        twin["event_id"] = "01a0f000-0000-7000-8000-000000000009"
        twin["markets"][0]["market_id"] = "01a0f000-0000-7000-8000-00000000000a"
        result = _compare(dict(NFL_SUMMARY, odds=None), kalshi=[_kalshi_event()], novig=[NOVIG_GAME_EVENT, twin])
        novig = result["data"]["sources"]["novig"]
        assert novig["outcome"] == "unmatched"
        assert "ambiguous" in novig["detail"].lower()
        assert _venue_quote_count(result, "novig") == {"home": 0, "away": 0}
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"


# Gemini compares NBA only: a minimal normalized NBA summary (BOS @ LAL).
NBA_SUMMARY = {
    "game_info": {"start_time": "2026-11-20T00:30Z"},
    "competitors": [
        {"home_away": "home", "team": {"name": "Los Angeles Lakers", "abbreviation": "LAL"}},
        {"home_away": "away", "team": {"name": "Boston Celtics", "abbreviation": "BOS"}},
    ],
    "odds": None,
}
NBA_KALSHI_EVENT = "KXNBAGAME-26NOV19BOSLAL"


def _gemini_market(ticker, home_buy, away_buy):
    from sports_skills.gemini._connector import LEAGUES

    def contract(label, side, buy):
        return {
            "label": label,
            "side": side,
            "status": "active",
            "market_state": "open",
            "is_combo": False,
            "buy_yes": buy,
        }

    return {
        "ticker": ticker,
        "league": LEAGUES["nba"][0],
        "market_type": "moneyline",
        "market_subject": "contest",
        "market_scope": "full_contest",
        "status": "active",
        "start_time": "2026-11-20T00:30:00Z",
        "outcomes": [contract("Los Angeles L", "home", home_buy), contract("Boston", "away", away_buy)],
    }


def _compare_nba(gemini):
    kalshi = _kalshi_event(
        NBA_KALSHI_EVENT,
        markets=[
            {"ticker": f"{NBA_KALSHI_EVENT}-LAL", "yes_price": 55},
            {"ticker": f"{NBA_KALSHI_EVENT}-BOS", "yes_price": 44},
        ],
    )
    with (
        patch("sports_skills.markets._connector._load_sport_module") as load,
        patch("sports_skills.markets._connector._search_kalshi") as k,
        patch("sports_skills.markets._connector._search_polymarket") as p,
        patch("sports_skills.markets._connector._search_prophetx") as px,
        patch("sports_skills.markets._connector._search_novig") as nv,
        patch("sports_skills.markets._connector._search_gemini") as gm,
    ):
        load.return_value = _sport_module(NBA_SUMMARY)
        k.return_value = [kalshi]
        p.return_value, px.return_value, nv.return_value = [], [], []
        gm.return_value = gemini
        return compare_odds({"params": {"sport": "nba", "event_id": "401900001"}})


class TestGeminiAmbiguityGuard:
    def test_a_single_gemini_moneyline_is_admitted(self):
        # Positive control: the fixture itself is a valid Gemini candidate.
        result = _compare_nba([{"event_ticker": "G1", "markets": [_gemini_market("G1", 0.56, 0.45)]}])
        assert result["data"]["sources"]["gemini"]["outcome"] == "ok"
        assert _venue_quote_count(result, "gemini") == {"home": 1, "away": 1}

    def test_two_distinct_gemini_moneylines_are_refused(self):
        result = _compare_nba(
            [
                {"event_ticker": "G1", "markets": [_gemini_market("G1", 0.56, 0.45)]},
                {"event_ticker": "G2", "markets": [_gemini_market("G2", 0.40, 0.30)]},
            ]
        )
        gemini = result["data"]["sources"]["gemini"]
        assert gemini["outcome"] == "unmatched"
        assert "ambiguous" in gemini["detail"].lower()
        assert _venue_quote_count(result, "gemini") == {"home": 0, "away": 0}
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert result["status"] is True


class TestEvaluateMarketRequiresADate:
    """No ESPN start time means no proof a dated ticker is this game."""

    def _evaluate(self, params, summary):
        with (
            patch("sports_skills.markets._connector._load_sport_module") as load,
            patch("sports_skills.markets._connector._search_polymarket") as search,
            patch("sports_skills.kalshi") as kalshi,
        ):
            load.return_value = _sport_module(summary)
            search.return_value = [POLY_GAME_MARKET]
            kalshi.get_market_orderbook.return_value = _kalshi_book_response()
            request = {"sport": "nfl", "event_id": "401872947", "fee_per_contract": 0.0}
            request.update(params)
            return evaluate_market({"params": request}), kalshi

    @pytest.mark.parametrize("start_time", ["", "not-a-timestamp"])
    def test_an_undated_event_refuses_a_december_ticker(self, start_time):
        result, kalshi = self._evaluate(
            {"kalshi_ticker": "KXNFLGAME-26DEC21NYGLAR-NYG", "outcome": 1},
            _dateless_summary(start_time),
        )
        assert result["status"] is False
        assert "start time" in result["message"].lower()
        # A refusal, not a priced bet with a warning stapled to it.
        assert result["data"] is None
        kalshi.get_market_orderbook.assert_not_called()

    def test_an_undated_event_refuses_the_matching_ticker_too(self):
        # Fail closed: without a date nothing distinguishes this ticker from
        # the December one above.
        result, _ = self._evaluate({"kalshi_ticker": KALSHI_AWAY_TICKER, "outcome": 1}, _dateless_summary())
        assert result["status"] is False
        assert "start time" in result["message"].lower()

    def test_an_undated_event_refuses_polymarket_discovery(self):
        result, _ = self._evaluate({"outcome": 1}, _dateless_summary())
        assert result["status"] is False
        assert "start time" in result["message"].lower()

    def test_a_december_ticker_is_refused_on_a_dated_event(self):
        result, _ = self._evaluate({"kalshi_ticker": "KXNFLGAME-26DEC21NYGLAR-NYG", "outcome": 1}, NFL_SUMMARY)
        assert result["status"] is False
        assert "2026-12-21" in result["message"]

    @pytest.mark.parametrize("ticker", ["KXNFLGAME-26SEP21NYGLAR-NYG", "KXNFLGAME-26SEP22NYGLAR-NYG"])
    def test_either_venue_calendar_day_remains_valid(self, ticker):
        # 00:15 UTC kickoff: Kalshi dates it by the US venue day, Polymarket by
        # the UTC day, and both name the same game.
        result, _ = self._evaluate({"kalshi_ticker": ticker, "outcome": 1}, NFL_SUMMARY)
        assert result["status"] is True, result["message"]
        assert result["data"]["market"]["ask"] == 0.27


class TestPickcenterNullShapes:
    """Optional ESPN containers arrive null or wrong-shaped; none may raise."""

    @pytest.mark.parametrize(
        "entries",
        [
            [{"moneyline": None}],
            [{"moneyline": {"home": None}}],
            [{"moneyline": {"home": {"close": None}, "away": {"close": {"odds": "+240"}}}}],
            [{"homeTeamOdds": None, "awayTeamOdds": None}],
            [{"provider": "unexpected", "moneyline": {}}],
            [{"provider": None, "homeTeamOdds": {"moneyLine": None}, "awayTeamOdds": None}],
            ["not-a-dict"],
        ],
    )
    def test_incomplete_or_wrong_shaped_entries_return_none(self, entries):
        from sports_skills._espn_base import normalize_summary_odds

        assert normalize_summary_odds({"pickcenter": entries}) is None

    def test_a_wrong_shaped_entry_does_not_hide_the_next_valid_provider(self):
        from sports_skills._espn_base import normalize_summary_odds

        summary = {
            "pickcenter": [
                {"provider": "unexpected", "moneyline": None},
                {
                    "provider": {"id": "100", "name": "Draft Kings", "priority": 1},
                    "homeTeamOdds": {"moneyLine": -298},
                    "awayTeamOdds": {"moneyLine": 240},
                },
            ]
        }
        odds = normalize_summary_odds(summary)
        assert odds["provider"] == "Draft Kings"
        assert (odds["home_odds"], odds["away_odds"]) == (-298, 240)

    def test_sides_are_never_stitched_across_a_broken_entry(self):
        from sports_skills._espn_base import normalize_summary_odds

        summary = {
            "pickcenter": [
                {
                    "provider": {"id": "38", "name": "Caesars", "priority": 1},
                    "moneyline": None,
                    "homeTeamOdds": {"moneyLine": -310},
                    "awayTeamOdds": None,
                },
                {
                    "provider": {"id": "100", "name": "Draft Kings", "priority": 2},
                    "homeTeamOdds": {"moneyLine": -298},
                    "awayTeamOdds": {"moneyLine": 240},
                },
            ]
        }
        odds = normalize_summary_odds(summary)
        assert odds["provider"] == "Draft Kings"
        assert odds["home_odds"] == -298

    def test_close_is_preferred_over_current_within_one_entry(self):
        from sports_skills._espn_base import normalize_summary_odds

        summary = {
            "pickcenter": [
                {
                    "provider": {"id": "100", "name": "Draft Kings", "priority": 1},
                    "moneyline": {"home": {"close": {"odds": "-298"}}, "away": {"close": {"odds": "+240"}}},
                    "homeTeamOdds": {"moneyLine": -375},
                    "awayTeamOdds": {"moneyLine": 295},
                },
            ]
        }
        odds = normalize_summary_odds(summary)
        assert odds["line"] == "close"
        assert (odds["home_odds"], odds["away_odds"]) == (-298, 240)


# ============================================================
# Per-quote provenance in compare_odds side_prices
# ============================================================

_PROVENANCE_KEYS = {"market_id", "contract_id", "outcome_id", "price_kind", "observed_at", "retrieved_at"}
_QUOTE_KEYS = {"venue", "implied_probability", "price_basis", "execution_guaranteed"} | _PROVENANCE_KEYS


def _novig_cached_event():
    """NOVIG_GAME_EVENT after a fetched book: `_search_novig` copies the book's
    outcome ids and its cached-snapshot metadata onto the market entry."""
    event = copy.deepcopy(NOVIG_GAME_EVENT)
    market = event["markets"][0]
    market["outcomes"][0]["id"] = "01a0f000-0000-7000-8000-0000000000b1"
    market["outcomes"][1]["id"] = "01a0f000-0000-7000-8000-0000000000b2"
    market.update(price_basis="cached_snapshot", retrieved_at="2026-09-21T23:40:00Z")
    return event


def _gemini_cached_market():
    """`_gemini_market` plus the contract ids and retrieval time gemini normalizes."""
    market = _gemini_market("G1", 0.56, 0.45)
    market["retrieved_at"] = "2026-11-19T23:10:00Z"
    for contract, suffix in zip(market["outcomes"], ("LAL", "BOS")):
        contract.update(id=f"contract-{suffix}", instrument_symbol=f"G1-{suffix}")
    return market


def _provenance_of(quote):
    return {key: quote[key] for key in sorted(_PROVENANCE_KEYS)}


class TestQuoteProvenance:
    @pytest.mark.parametrize(
        ("bid", "ask", "away", "home", "kind"),
        [
            (0.40, 0.41, 0.41, 0.60, "book_ask"),  # a live book ahead of the listing price
            (0.05, 0.95, 0.265, 0.735, "outcome_price"),  # too wide for its prices to mean anything
            (0, 0, 0.265, 0.735, "outcome_price"),  # an empty book
        ],
    )
    def test_polymarket_is_priced_from_its_order_book_when_the_book_is_tight(self, bid, ask, away, home, kind):
        book = {"status": True, "data": {"best_bid": bid, "best_ask": ask}}
        with (
            patch("sports_skills.markets._connector._poly_buy_prices", _poly_buy_prices),
            patch("sports_skills.polymarket.get_order_book", return_value=book),
        ):
            result = _compare(NFL_SUMMARY, poly=[copy.deepcopy(POLY_GAME_MARKET)])
        quotes = {
            side: next(q for q in result["data"]["side_prices"][side]["quotes"] if q["venue"] == "polymarket")
            for side in ("home", "away")
        }
        assert (quotes["away"]["implied_probability"], quotes["home"]["implied_probability"]) == (away, home)
        assert quotes["away"]["price_kind"] == quotes["home"]["price_kind"] == kind

    @pytest.mark.parametrize(
        ("listed", "book", "away", "home", "kind"),
        [
            # The listing's own quotes never price a comparison: only the live book does.
            ({}, (0.40, 0.41), 0.41, 0.60, "book_ask"),  # listed without a bid
            ({"buy_price": (0.27, 0.74)}, (0.05, 0.95), 0.265, 0.735, "outcome_price"),  # listed tight, live wide
            ({}, (0.05, 0.95), 0.265, 0.735, "outcome_price"),  # both wide
        ],
    )
    def test_a_listings_quotes_do_not_change_a_comparison(self, listed, book, away, home, kind):
        raw = copy.deepcopy(POLY_GAME_MARKET)
        raw.update(id=raw.pop("market_id"), question=raw.pop("title"), status="active")
        for i, outcome in enumerate(raw["outcomes"]):
            outcome.update(name=outcome.pop("outcome"), clob_token_id=outcome.pop("token_id"))
            if listed:
                outcome["buy_price"] = listed["buy_price"][i]
        with patch("sports_skills.polymarket.search_markets", return_value={"status": True, "data": {"markets": [raw]}}):
            poly = _search_polymarket("Game", "nfl")
        reply = {"status": True, "data": {"best_bid": book[0], "best_ask": book[1]}}
        with (
            patch("sports_skills.markets._connector._poly_buy_prices", _poly_buy_prices),
            patch("sports_skills.polymarket.get_order_book", return_value=reply),
        ):
            result = _compare(NFL_SUMMARY, poly=poly)
        quotes = {
            side: next(q for q in result["data"]["side_prices"][side]["quotes"] if q["venue"] == "polymarket")
            for side in ("home", "away")
        }
        assert (quotes["away"]["implied_probability"], quotes["home"]["implied_probability"]) == (away, home)
        assert quotes["away"]["price_kind"] == quotes["home"]["price_kind"] == kind

    def test_every_venue_quote_carries_its_own_identity_and_provenance(self):
        prophetx = _prophetx_event([PROPHETX_FULL_GAME_MARKET])
        result = _compare(
            NFL_SUMMARY,
            kalshi=[_kalshi_event()],
            poly=[POLY_GAME_MARKET],
            prophetx=[prophetx],
            novig=[_novig_cached_event()],
            us=POLY_US_EVENT,
        )
        side_prices = result["data"]["side_prices"]
        for side in ("home", "away"):
            assert all(set(q) == _QUOTE_KEYS for q in side_prices[side]["quotes"])
            assert _venues(result, side) == ["espn", "polymarket", "polymarket_us", "prophetx", "novig", "kalshi"]

        home = {q["venue"]: _provenance_of(q) for q in side_prices["home"]["quotes"]}
        away = {q["venue"]: _provenance_of(q) for q in side_prices["away"]["quotes"]}
        unknown = dict.fromkeys(_PROVENANCE_KEYS)

        # ESPN: a sportsbook close line, no contract ids, no published capture time.
        assert home["espn"] == away["espn"] == dict(unknown, price_kind="american_moneyline_close")
        # Polymarket: the selected market and the outcome's own CLOB token.
        assert home["polymarket"] == dict(unknown, market_id="5320", contract_id="222", price_kind="outcome_price")
        assert away["polymarket"] == dict(unknown, market_id="5320", contract_id="111", price_kind="outcome_price")
        # Polymarket US: one instrument per market; the side is long or short.
        us = dict(unknown, market_id=POLY_US_SLUG, contract_id=POLY_US_SLUG, price_kind="book_ask")
        assert home["polymarket_us"] == dict(us, outcome_id="short")
        assert away["polymarket_us"] == dict(us, outcome_id="long")
        # ProphetX: the per-event market key; the search shape keeps no outcome ids.
        assert (
            home["prophetx"]
            == away["prophetx"]
            == dict(unknown, market_id="1700008786:219", price_kind="odds_american")
        )
        # Novig: cached derived ask with the book's ORIGINAL retrieval time.
        novig_market = "01a0f000-0000-7000-8000-000000000002"
        assert home["novig"] == dict(
            unknown,
            market_id=novig_market,
            outcome_id="01a0f000-0000-7000-8000-0000000000b1",
            price_kind="derived_ask",
            retrieved_at="2026-09-21T23:40:00Z",
        )
        assert away["novig"]["outcome_id"] == "01a0f000-0000-7000-8000-0000000000b2"
        # Kalshi: the validated ticker per side, under its event; a buy price.
        assert home["kalshi"] == dict(unknown, market_id="KXNFLGAME-26SEP21NYGLAR", contract_id=KALSHI_HOME_TICKER, price_kind="buy_yes")
        assert away["kalshi"] == dict(unknown, market_id="KXNFLGAME-26SEP21NYGLAR", contract_id=KALSHI_AWAY_TICKER, price_kind="buy_yes")
        # Nothing was dated: kickoff is never an observation time.
        assert all(q["observed_at"] is None for s in ("home", "away") for q in side_prices[s]["quotes"])

        # Numbers and existing keys are untouched; ranking and arbitrage are withheld.
        assert [q["implied_probability"] for q in side_prices["away"]["quotes"][1:]] == [0.265, 0.28, 0.2703, 0.28, 0.26]
        assert all(
            q["price_basis"] == "reference" and q["execution_guaranteed"] is False
            for s in ("home", "away")
            for q in side_prices[s]["quotes"]
        )
        assert side_prices["away"]["lowest_reference"] is None
        assert result["data"]["arbitrage_check"] is None
        assert result["data"]["completeness"]["complete"] is True

        # The catalog-shaped fixture (no book metadata) stays unknown, not invented.
        plain = _compare(dict(NFL_SUMMARY, odds=None), novig=[NOVIG_GAME_EVENT])
        quote = plain["data"]["side_prices"]["home"]["quotes"][0]
        assert quote["venue"] == "novig"
        assert (quote["outcome_id"], quote["retrieved_at"], quote["observed_at"]) == (None, None, None)
        assert quote["price_kind"] == "derived_ask"

    def test_gemini_buy_yes_keeps_contract_identity_and_original_retrieval(self):
        cached = _compare_nba([{"event_ticker": "G1", "markets": [_gemini_cached_market()]}])
        quotes = {q["venue"]: q for q in cached["data"]["side_prices"]["home"]["quotes"]}
        assert _provenance_of(quotes["gemini"]) == {
            "contract_id": "G1-LAL",
            "market_id": "G1",
            "observed_at": None,
            "outcome_id": "contract-LAL",
            "price_kind": "buy_yes",
            "retrieved_at": "2026-11-19T23:10:00Z",
        }
        assert quotes["gemini"]["implied_probability"] == 0.56
        assert quotes["kalshi"]["contract_id"] == f"{NBA_KALSHI_EVENT}-LAL"

        plain = _compare_nba([{"event_ticker": "G1", "markets": [_gemini_market("G1", 0.56, 0.45)]}])
        quote = next(q for q in plain["data"]["side_prices"]["away"]["quotes"] if q["venue"] == "gemini")
        assert (quote["contract_id"], quote["outcome_id"], quote["retrieved_at"]) == (None, None, None)
        assert (quote["market_id"], quote["price_kind"]) == ("G1", "buy_yes")


# ============================================================
# Reference ranking — admitted quotes are not proven comparable
# ============================================================
#
# Admission proves a quote prices THIS game's full-game moneyline. It does not
# prove the venues settle identically (ties, postponement, overtime, voids) or
# that their prices were observed at the same moment: ESPN is an undated line,
# Kalshi/Polymarket/ProphetX carry no observation time, and Novig/Gemini are
# cached snapshots whose retrieved_at is a fetch time, not a quote time. Until
# such evidence exists, no quote may be ranked "lowest" and no pool may be
# called an arbitrage check — but every admitted quote and all coverage stay.


def _assert_unranked(result):
    data = result["data"]
    assert data["ranking_status"] == "insufficient_evidence"
    assert data["side_prices"]["home"]["lowest_reference"] is None
    assert data["side_prices"]["away"]["lowest_reference"] is None
    assert data["arbitrage_check"] is None
    assert data["price_basis"] == "reference"


class TestReferenceRankingRequiresEvidence:
    def test_cached_novig_and_every_admitted_venue_are_kept_but_not_ranked(self):
        result = _compare(
            NFL_SUMMARY,
            kalshi=[_kalshi_event()],
            poly=[POLY_GAME_MARKET],
            prophetx=[_prophetx_event([PROPHETX_FULL_GAME_MARKET])],
            novig=[_novig_cached_event()],
            us=POLY_US_EVENT,
        )
        assert result["status"] is True, result["message"]
        _assert_unranked(result)
        side_prices = result["data"]["side_prices"]
        # Every admitted quote survives, in order, with its numbers and provenance.
        for side in ("home", "away"):
            assert _venues(result, side) == ["espn", "polymarket", "polymarket_us", "prophetx", "novig", "kalshi"]
            assert all(set(q) == _QUOTE_KEYS for q in side_prices[side]["quotes"])
        assert [q["implied_probability"] for q in side_prices["home"]["quotes"][1:]] == [0.735, 0.74, 0.7333, 0.74, 0.73]
        assert [q["implied_probability"] for q in side_prices["away"]["quotes"][1:]] == [0.265, 0.28, 0.2703, 0.28, 0.26]
        novig = next(q for q in side_prices["home"]["quotes"] if q["venue"] == "novig")
        assert novig["retrieved_at"] == "2026-09-21T23:40:00Z"
        # Coverage is untouched: every source still counts as usable.
        assert all(report["outcome"] == "ok" for report in result["data"]["sources"].values())
        assert result["data"]["completeness"]["complete"] is True
        assert sorted(result["data"]["completeness"]["usable_sources"]) == [
            "espn",
            "kalshi",
            "novig",
            "polymarket",
            "polymarket_us",
            "prophetx",
        ]
        assert result["data"]["polymarket_markets"] == [POLY_GAME_MARKET]

    def test_cached_gemini_with_low_composite_prices_is_not_an_arbitrage(self):
        # Gemini LAL 0.40 + Kalshi BOS 0.44 = 0.84 < 1: a composite that looks
        # like a cross-venue arbitrage, built from a cached snapshot and an
        # undated Kalshi price with no settlement-equivalence proof.
        market = _gemini_market("G1", 0.40, 0.47)
        market["retrieved_at"] = "2026-11-19T23:10:00Z"
        for contract, suffix in zip(market["outcomes"], ("LAL", "BOS")):
            contract.update(id=f"contract-{suffix}", instrument_symbol=f"G1-{suffix}")
        result = _compare_nba([{"event_ticker": "G1", "markets": [market]}])
        assert result["status"] is True, result["message"]
        _assert_unranked(result)
        side_prices = result["data"]["side_prices"]
        assert [(q["venue"], q["implied_probability"]) for q in side_prices["home"]["quotes"]] == [
            ("kalshi", 0.55),
            ("gemini", 0.40),
        ]
        assert [(q["venue"], q["implied_probability"]) for q in side_prices["away"]["quotes"]] == [
            ("kalshi", 0.44),
            ("gemini", 0.47),
        ]
        gemini = next(q for q in side_prices["home"]["quotes"] if q["venue"] == "gemini")
        assert gemini["retrieved_at"] == "2026-11-19T23:10:00Z"
        assert result["data"]["sources"]["gemini"]["outcome"] == "ok"
        assert result["data"]["sources"]["kalshi"]["outcome"] == "ok"
        assert sorted(result["data"]["completeness"]["usable_sources"]) == ["gemini", "kalshi"]

    def test_no_admitted_quotes_reports_no_quotes(self):
        result = _compare(dict(NFL_SUMMARY, odds=None))
        data = result["data"]
        assert data["ranking_status"] == "no_quotes"
        for side in ("home", "away"):
            assert data["side_prices"][side]["quotes"] == []
            assert data["side_prices"][side]["lowest_reference"] is None
        assert data["arbitrage_check"] is None


class TestPolymarketBookBounds:
    """The book prices both outcomes only when it is real and tight: two prices strictly inside (0, 1)."""

    @staticmethod
    def buy(bid, ask):
        book = {"status": True, "data": {"best_bid": bid, "best_ask": ask}}
        with patch("sports_skills.polymarket.get_order_book", return_value=book):
            return _poly_buy_prices("111")

    @pytest.mark.parametrize(
        ("bid", "ask", "expected"),
        [
            (0.30, 0.40, (0.40, 0.70)),  # exactly the allowed spread; 0.40 - 0.30 is 0.10000000000000003 in floats
            (0.70, 0.80, (0.80, 0.30)),  # the same spread higher up the book
            (0.20, 0.30, (0.30, 0.80)),
            (0.50, 0.50, (0.50, 0.50)),  # a locked book
        ],
    )
    def test_a_book_at_the_spread_limit_is_priced(self, bid, ask, expected):
        assert self.buy(bid, ask) == expected

    def test_the_book_comes_through_the_order_book_reader(self):
        """The real get_order_book turns the CLOB's string prices into floats; only its request is stubbed."""
        response = {"bids": [{"price": "0.30", "size": "10"}], "asks": [{"price": "0.40", "size": "10"}]}
        with patch("sports_skills.polymarket._connector._clob_request", return_value=response):
            assert _poly_buy_prices("111") == (0.40, 0.70)

    @pytest.mark.parametrize(
        ("bid", "ask"),
        [
            (0.30, 0.4001),  # just over the limit
            (0.20, 0.31),
            (0.45, 0.40),  # crossed
            (1.0, 1.05),  # bid at 1
            (0.99, 1.08),  # ask above 1
            (0.0, 0.05),  # zero
            (-0.05, 0.02),  # negative
            (None, 0.40),
            (0.30, None),
            ("0.30", "0.40"),  # strings are not levels
            (float("nan"), 0.40),
            (0.30, float("inf")),
            (True, True),  # a bool is not a price
            (0.95, 1.0),  # ask at 1
            (0.95, 1.01),  # ask above 1
            (-0.01, 0.05),  # negative bid
            (0.000001, 0.000001),  # valid levels, but the price rounds to 0
            (0.999999, 0.999999),  # valid levels, but the price rounds to 1
        ],
    )
    def test_an_invalid_book_is_not_priced(self, bid, ask):
        assert self.buy(bid, ask) is None

    @pytest.mark.parametrize(
        ("bid", "ask"),
        [(0.99, 1.08), (1.0, 1.05), (-0.05, 0.02), ("0.30", "0.40"), (float("nan"), 0.40), (True, True)],
    )
    def test_an_invalid_book_falls_back_to_the_listing_price(self, bid, ask):
        book = {"status": True, "data": {"best_bid": bid, "best_ask": ask}}
        with (
            patch("sports_skills.markets._connector._poly_buy_prices", _poly_buy_prices),
            patch("sports_skills.polymarket.get_order_book", return_value=book),
        ):
            result = _compare(NFL_SUMMARY, poly=[copy.deepcopy(POLY_GAME_MARKET)])
        quotes = [
            q
            for side in ("home", "away")
            for q in result["data"]["side_prices"][side]["quotes"]
            if q["venue"] == "polymarket"
        ]
        assert sorted(q["implied_probability"] for q in quotes) == [0.265, 0.735]
        assert all(0 < q["implied_probability"] < 1 and q["price_kind"] == "outcome_price" for q in quotes)

    def test_the_listed_market_keeps_the_listing_prices(self):
        """The book prices the quotes; the polymarket_markets evidence still shows what the listing returned."""
        listed = copy.deepcopy(POLY_GAME_MARKET)
        book = {"status": True, "data": {"best_bid": 0.40, "best_ask": 0.41}}
        with (
            patch("sports_skills.markets._connector._poly_buy_prices", _poly_buy_prices),
            patch("sports_skills.polymarket.get_order_book", return_value=book),
        ):
            result = _compare(NFL_SUMMARY, poly=[listed])
        data = result["data"]
        quotes = [
            q for side in ("home", "away") for q in data["side_prices"][side]["quotes"] if q["venue"] == "polymarket"
        ]
        assert sorted(q["implied_probability"] for q in quotes) == [0.41, 0.6]
        assert [o["price"] for o in data["polymarket_markets"][0]["outcomes"]] == [0.265, 0.735]
        assert [o["price"] for o in listed["outcomes"]] == [0.265, 0.735]
