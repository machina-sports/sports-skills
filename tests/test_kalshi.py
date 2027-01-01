"""Unit tests for the kalshi module (no network)."""

import json
import threading
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from sports_skills.kalshi import _connector as k
from sports_skills.kalshi import get_market
from sports_skills.kalshi._connector import (
    KALSHI_SERIES,
    KALSHI_TEAMS,
    _live_http_fetch,
    _price_cents,
    _volume_units,
    get_markets,
    get_todays_events,
    search_markets,
)


def test_market_card_wire_fixture():
    fixture = json.loads((Path(__file__).parent / "fixtures/kalshi-turn-v1.json").read_text())
    expected = fixture["toolResult"]
    ticker = fixture["result"]["markets"][0]["id"]
    with patch("sports_skills.kalshi._connector._request", return_value={"market": expected["data"].copy()}) as fetch:
        assert get_market(ticker=ticker) == expected
    fetch.assert_called_once_with(f"/markets/{ticker}", ttl=60)


def _scheduled_game(sport, away_abbr, away_name, home_abbr, home_name, start_time):
    """A row in the shape `_extract_games` hands `get_todays_markets` (as in test_markets)."""
    return {
        "sport": sport,
        "event_id": "401900000",
        "name": f"{away_name} at {home_name}",
        "short_name": f"{away_abbr} @ {home_abbr}",
        "start_time": start_time,
        "status": "scheduled",
        "status_detail": "",
        "home": {"name": home_name, "abbreviation": home_abbr, "id": "1"},
        "away": {"name": away_name, "abbreviation": away_abbr, "id": "2"},
        "espn_odds": {},
    }


class TestPriceCents:
    def test_legacy_cent_field(self):
        assert _price_cents({"yes_bid": 29}, "yes_bid") == 29

    def test_dollars_fallback(self):
        # Kalshi's API migration: nested /events markets only carry the
        # *_dollars string form.
        assert _price_cents({"yes_bid_dollars": "0.2900"}, "yes_bid") == 29

    def test_legacy_zero_falls_through_to_dollars(self):
        assert _price_cents({"yes_bid": 0, "yes_bid_dollars": "0.1630"}, "yes_bid") == 16

    def test_both_missing(self):
        assert _price_cents({}, "yes_bid") == 0

    def test_malformed_dollars(self):
        assert _price_cents({"last_price_dollars": "n/a"}, "last_price") == 0

    def test_true_zero_price(self):
        assert _price_cents({"yes_bid_dollars": "0.0000"}, "yes_bid") == 0

    def test_dollars_above_one(self):
        assert _price_cents({"last_price_dollars": "1.5000"}, "last_price") == 150


class TestVolumeUnits:
    def test_legacy_volume(self):
        assert _volume_units({"volume": 357}) == 357

    def test_fp_fallback(self):
        assert _volume_units({"volume_fp": "5499371.43"}) == 5499371.43

    def test_missing(self):
        assert _volume_units({}) == 0

    def test_malformed_fp(self):
        assert _volume_units({"volume_fp": "n/a"}) == 0

    def test_true_zero_fp(self):
        assert _volume_units({"volume_fp": "0.00"}) == 0


class TestWorldCupSeries:
    def test_worldcup_series_present(self):
        tickers = KALSHI_SERIES["worldcup"]
        assert "KXMENWORLDCUP" in tickers
        assert "KXWCGAME" in tickers


class TestF1Series:
    def test_f1_in_sports_config(self):
        # #162: F1 series (live-verified on /series?category=Sports) were missing.
        from sports_skills.kalshi._connector import get_sports_config

        sports = {s["sport"]: s["series_tickers"] for s in get_sports_config({})["data"]["sports"]}
        assert "f1" in sports
        for ticker in ("KXF1", "KXF1CONSTRUCTORS", "KXF1RACE", "KXF1POLE", "KXF1RACESPRINT"):
            assert ticker in sports["f1"]


class TestGetTodaysEventsNormalization:
    @patch("sports_skills.kalshi._connector._request")
    def test_nested_markets_get_cent_fields(self, mock_request):
        # Nested /events markets carry only the *_dollars form post-migration;
        # get_todays_events re-injects the documented 0-100 cent fields.
        mock_request.return_value = {
            "events": [
                {
                    "event_ticker": "KXTEST-1",
                    "title": "Test Event",
                    "markets": [
                        {
                            "ticker": "KXTEST-1-A",
                            "yes_bid_dollars": "0.1630",
                            "no_bid_dollars": "0.8400",
                            "last_price_dollars": "0.1680",
                            "volume_fp": "123.45",
                        }
                    ],
                }
            ]
        }

        result = get_todays_events({"params": {"sport": "mls"}})

        assert result["status"] is True
        m = result["data"]["events"][0]["markets"][0]
        # Exact, as search_markets shows them: one market never shows two prices.
        assert m["yes_bid"] == 16.3
        assert m["no_bid"] == 84
        assert m["last_price"] == 17
        assert m["volume"] == 123.45


class TestGetMarketOrderbook:
    @patch("sports_skills.kalshi._connector._request")
    def test_orderbook_fp_preferred(self, mock_request):
        mock_request.return_value = {
            "orderbook_fp": {
                "yes_dollars": [["0.1600", "42.55"]],
                "no_dollars": [["0.8300", "100.00"]],
            }
        }
        from sports_skills.kalshi._connector import get_market_orderbook

        result = get_market_orderbook({"params": {"ticker": "KXTEST-1-A"}})
        assert result["status"] is True
        assert result["data"]["orderbook"]["yes_dollars"] == [["0.1600", "42.55"]]

    @patch("sports_skills.kalshi._connector._request")
    def test_legacy_orderbook_fallback(self, mock_request):
        mock_request.return_value = {"orderbook": {"yes": [[16, 42]], "no": [[83, 100]]}}
        from sports_skills.kalshi._connector import get_market_orderbook

        result = get_market_orderbook({"params": {"ticker": "KXTEST-1-A"}})
        assert result["data"]["orderbook"]["yes"] == [[16, 42]]

    def test_ticker_required(self):
        from sports_skills.kalshi._connector import get_market_orderbook

        result = get_market_orderbook({"params": {}})
        assert result["status"] is False


class TestEventsPagination:
    """search_markets/get_todays_events must follow the /events cursor —
    a single un-paged call drops the soonest matchdays of large series."""

    @staticmethod
    def _event(i, n_markets=3):
        return {
            "event_ticker": f"KXWCGAME-26JUN{i:02d}AAABBB",
            "title": f"Team A vs Team B {i}",
            "markets": [
                {
                    "ticker": f"KXWCGAME-26JUN{i:02d}AAABBB-{j}",
                    "title": "Winner?",
                    "subtitle": "",
                    "yes_bid": 50,
                    "no_bid": 50,
                    "last_price": 50,
                    "volume": 100,
                    "status": "active",
                }
                for j in range(n_markets)
            ],
        }

    @patch("sports_skills.kalshi._connector._request")
    def test_search_markets_follows_cursor(self, mock_request):
        from sports_skills.kalshi._connector import search_markets

        page1 = {"events": [self._event(i) for i in range(1, 201)], "cursor": "next-page"}
        page2 = {"events": [self._event(i) for i in range(201, 251)], "cursor": ""}
        mock_request.side_effect = [page1, page2]

        result = search_markets({"params": {"series_ticker": "KXWCGAME", "limit": 1000}})
        assert result["status"] is True
        # 250 events x 3 markets — everything past the first page included.
        assert result["data"]["count"] == 750
        assert mock_request.call_count == 2
        # Second call carried the cursor.
        assert (
            mock_request.call_args_list[1].kwargs.get("params", {}).get("cursor") == "next-page"
            or mock_request.call_args_list[1][1].get("params", {}).get("cursor") == "next-page"
        )

    @patch("sports_skills.kalshi._connector._request")
    def test_limit_caps_total_and_stops_paging(self, mock_request):
        from sports_skills.kalshi._connector import search_markets

        page1 = {"events": [self._event(i) for i in range(1, 51)], "cursor": "more"}
        mock_request.side_effect = [page1]

        result = search_markets({"params": {"series_ticker": "KXWCGAME", "limit": 50}})
        assert result["status"] is True
        # 50 events fetched (= limit) -> no second page requested.
        assert mock_request.call_count == 1

    @patch("sports_skills.kalshi._connector._request")
    def test_later_page_failure_returns_partial(self, mock_request):
        from sports_skills.kalshi._connector import search_markets

        page1 = {"events": [self._event(i) for i in range(1, 201)], "cursor": "next"}
        boom = {"error": True, "status_code": 500, "message": "upstream"}
        mock_request.side_effect = [page1, boom]

        result = search_markets({"params": {"series_ticker": "KXWCGAME", "limit": 1000}})
        assert result["status"] is True
        assert result["data"]["count"] == 600  # first page preserved

    @patch("sports_skills.kalshi._connector._request")
    def test_get_todays_events_follows_cursor(self, mock_request):
        page1 = {"events": [self._event(i) for i in range(1, 201)], "cursor": "n2"}
        page2 = {"events": [self._event(i) for i in range(201, 221)], "cursor": ""}
        # get_todays_events iterates every series of the sport; return empty
        # final pages for the remaining worldcup series.
        empty = {"events": [], "cursor": ""}
        mock_request.side_effect = [page1, page2] + [empty] * 20

        result = get_todays_events({"params": {"sport": "worldcup", "limit": 1000}})
        assert result["status"] is True
        assert result["data"]["count"] == 220

    @patch("sports_skills.kalshi._connector._request")
    def test_all_series_failing_returns_error(self, mock_request):
        from sports_skills.kalshi._connector import search_markets

        # Every series' first page fails — must NOT look like "no markets".
        mock_request.return_value = {"error": True, "status_code": 503, "message": "down"}

        result = search_markets({"params": {"sport": "worldcup", "limit": 50}})
        assert result["status"] is False
        assert "503" in result["message"]

        result = get_todays_events({"params": {"sport": "worldcup", "limit": 50}})
        assert result["status"] is False
        assert "503" in result["message"]


class TestSearchQueryMatching:
    """Cross-venue callers (markets.compare_odds) build "<away> <home>"
    queries whose tokens are never contiguous in Kalshi titles."""

    def test_mascot_expansion_does_not_reduce_multi_team_query_to_one_token(self, monkeypatch):
        events = {
            "events": [
                self._game_event("BOS-NYK", "Boston Celtics vs New York Knicks"),
                self._game_event("LAL-BOS", "Los Angeles Lakers vs Boston Celtics"),
            ],
            "cursor": "",
        }
        monkeypatch.setattr("sports_skills.kalshi._connector._request", lambda *_args, **_kwargs: events)

        result = search_markets(
            {"params": {"series_ticker": "KXNBAGAME", "query": "Los Angeles Lakers Boston Celtics"}}
        )

        assert [m["event_ticker"] for m in result["data"]["markets"]] == ["LAL-BOS"]

    def test_token_matching_uses_word_boundaries(self, monkeypatch):
        events = {
            "events": [
                self._game_event("BAD", "Programs featuring Eagles"),
                self._game_event("GOOD", "Rams vs Eagles"),
            ],
            "cursor": "",
        }
        monkeypatch.setattr("sports_skills.kalshi._connector._request", lambda *_args, **_kwargs: events)

        result = search_markets({"params": {"series_ticker": "KXNFLGAME", "query": "Rams Eagles"}})

        assert [m["event_ticker"] for m in result["data"]["markets"]] == ["GOOD"]

    def test_mascot_alias_cannot_be_satisfied_by_other_teams_city(self, monkeypatch):
        events = {
            "events": [
                self._game_event("WRONG", "Los Angeles Lakers vs Boston Bruins"),
                self._game_event("RIGHT", "Los Angeles Lakers vs Boston Celtics"),
            ],
            "cursor": "",
        }
        monkeypatch.setattr("sports_skills.kalshi._connector._request", lambda *_args, **_kwargs: events)

        result = search_markets(
            {"params": {"series_ticker": "KXNBAGAME", "query": "Los Angeles Lakers Boston Celtics"}}
        )

        assert [m["event_ticker"] for m in result["data"]["markets"]] == ["RIGHT"]

    def test_tokens_must_not_span_market_title_and_subtitle(self, monkeypatch):
        event = self._game_event("BAD", "Unrelated event")
        event["markets"][0]["title"] = "Lakers winner"
        event["markets"][0]["subtitle"] = "Celtics season wins"
        monkeypatch.setattr(
            "sports_skills.kalshi._connector._request",
            lambda *_args, **_kwargs: {"events": [event], "cursor": ""},
        )

        result = search_markets({"params": {"series_ticker": "KXNBAGAME", "query": "Lakers Celtics"}})

        assert result["data"]["markets"] == []

    def test_season_winner_queries_find_the_champion_event(self, monkeypatch):
        """Kalshi titles the NBA title event "2027 Pro Basketball Champion":
        no "NBA", no "championship"/"title"/"winner"."""
        events = {
            "events": [
                self._game_event("KXNBA-27", "2027 Pro Basketball Champion"),
                self._game_event("KXNBAGAME-26DEC18LALMIN", "Los Angeles L vs Minnesota"),
            ],
            "cursor": "",
        }
        monkeypatch.setattr("sports_skills.kalshi._connector._request", lambda *_args, **_kwargs: events)

        for query in ("NBA champion", "NBA championship", "NBA title", "2027 winner", "NBA 2027 champions"):
            result = search_markets({"params": {"sport": "nba", "query": query, "status": "open"}})
            assert {m["event_ticker"] for m in result["data"]["markets"]} == {"KXNBA-27"}, query
        result = search_markets({"params": {"sport": "nba", "query": "NBA"}})
        assert {m["event_ticker"] for m in result["data"]["markets"]} == {"KXNBA-27", "KXNBAGAME-26DEC18LALMIN"}
        result = search_markets({"params": {"sport": "nba", "query": "Lakers Timberwolves"}})
        assert {m["event_ticker"] for m in result["data"]["markets"]} == {"KXNBAGAME-26DEC18LALMIN"}

    @staticmethod
    def _game_event(ticker, title):
        return {
            "event_ticker": ticker,
            "title": title,
            "markets": [
                {
                    "ticker": f"{ticker}-W",
                    "title": "Winner?",
                    "subtitle": "",
                    "yes_bid": 55,
                    "no_bid": 45,
                    "last_price": 55,
                    "volume": 100,
                    "status": "active",
                }
            ],
        }

    @patch("sports_skills.kalshi._connector._request")
    def test_two_token_query_matches_non_contiguous_title(self, mock_request):
        from sports_skills.kalshi._connector import search_markets

        mock_request.return_value = {
            "events": [
                self._game_event("KXMLBGAME-26AUG17BALTB", "Orioles vs Rays Winner?"),
                self._game_event("KXMLBGAME-26AUG17NYYTOR", "Yankees vs Blue Jays Winner?"),
            ],
            "cursor": "",
        }

        result = search_markets({"params": {"series_ticker": "KXMLBGAME", "query": "Orioles Rays"}})
        assert result["status"] is True
        titles = {m["event_title"] for m in result["data"]["markets"]}
        assert titles == {"Orioles vs Rays Winner?"}

    @patch("sports_skills.kalshi._connector._request")
    def test_two_token_query_requires_all_tokens(self, mock_request):
        from sports_skills.kalshi._connector import search_markets

        mock_request.return_value = {
            "events": [self._game_event("KXMLBGAME-26AUG17BALTB", "Orioles vs Rays Winner?")],
            "cursor": "",
        }

        result = search_markets({"params": {"series_ticker": "KXMLBGAME", "query": "Orioles Yankees"}})
        assert result["status"] is True
        assert result["data"]["markets"] == []


class TestSearchByTeamName:
    """Kalshi names teams by city ("Buffalo vs Denver"); callers write nicknames and full names."""

    @staticmethod
    def _found(sport, query, *titles):
        events = [
            {"event_ticker": f"E{i}", "title": title, "markets": [{"ticker": f"M{i}", "title": "Winner?"}]}
            for i, title in enumerate(titles)
        ]
        with patch("sports_skills.kalshi._connector._request", return_value={"events": events, "cursor": ""}):
            data = search_markets({"params": {"sport": sport, "query": query}})["data"]
        return [m["event_title"] for m in data["markets"]]

    @pytest.mark.parametrize(
        "sport, title, queries",
        [
            (
                "nfl",
                "Buffalo vs Denver",
                ["Bills", "Bills Broncos", "Bills at Broncos", "Buffalo Bills", "Buffalo Bills vs. Denver Broncos"],
            ),
            ("nfl", "New York G vs Los Angeles R", ["Giants", "New York Giants at Los Angeles Rams", "NY Giants"]),
            ("nba", "Dallas vs Golden State", ["Mavericks at Warriors", "Dallas Mavericks", "Mavs", "Golden State"]),
            ("nba", "Portland vs Los Angeles L", ["Trail Blazers", "Portland Trail Blazers", "LA Lakers", "Blazers"]),
            ("nhl", "Columbus vs Vegas", ["Blue Jackets", "Vegas Golden Knights", "Golden Knights Blue Jackets"]),
            ("nhl", "New York R vs Los Angeles", ["Rangers", "New York Rangers", "Kings", "Los Angeles Kings"]),
            ("mlb", "Chicago WS vs Boston", ["White Sox", "Chicago White Sox at Boston Red Sox", "Red Sox"]),
            ("wnba", "Indiana vs Las Vegas", ["Fever", "Indiana Fever", "Las Vegas Aces", "Fever at Aces"]),
        ],
    )
    def test_nicknames_and_full_names_find_the_city_title(self, sport, title, queries):
        other = {"nfl": "New York J vs Los Angeles C", "nba": "Los Angeles C vs Denver"}.get(sport, "Utah vs Texas")
        for query in queries:
            assert self._found(sport, query, other, title) == [title], query

    def test_a_shared_nickname_means_the_team_of_that_league(self):
        assert self._found("mlb", "Giants", "San Francisco vs New York M", "New York Y vs Boston") == [
            "San Francisco vs New York M"
        ]
        assert self._found("nhl", "Kings", "Sacramento vs Utah") == []

    def test_every_team_of_the_five_leagues_is_covered(self):
        assert {league: len(teams) for league, teams in KALSHI_TEAMS.items()} == {
            "nba": 30,
            "nfl": 32,
            "nhl": 32,
            "mlb": 30,
            "wnba": 15,
        }

    @staticmethod
    def _champion(sport, query, title, *teams):
        events = [
            {
                "event_ticker": "FUTURE",
                "title": title,
                "markets": [{"ticker": t, "title": f"Will {t} win the title?"} for t in teams],
            }
        ]
        with patch("sports_skills.kalshi._connector._request", return_value={"events": events, "cursor": ""}):
            return [
                m["ticker"] for m in search_markets({"params": {"sport": sport, "query": query}})["data"]["markets"]
            ]

    @pytest.mark.parametrize(
        "sport, query, title",
        [
            ("nfl", "Super Bowl", "Pro Football Champion"),
            ("nfl", "super bowl winner odds", "Pro Football Champion"),
            ("mlb", "World Series", "2027 Pro Baseball Champion"),
            ("nba", "NBA Finals winner", "2027 Pro Basketball Champion"),
            ("nhl", "Stanley Cup", "2026-27 Stanley Cup® Final Winner"),
            ("nfl", "Super Bowl moneyline", "Pro Football Champion"),
        ],
    )
    def test_a_title_by_its_popular_name_finds_the_champion_market(self, sport, query, title):
        assert self._champion(sport, query, title, "Buffalo", "Denver") == ["Buffalo", "Denver"]

    def test_a_title_by_its_popular_name_is_not_hidden_by_the_games(self):
        # "moneyline" asks for a game's winner market first; no game is the Super Bowl.
        game = {"event_ticker": "KXNFLGAME-26DEC22BUFDEN", "title": "Buffalo vs Denver", "markets": [{"ticker": "G"}]}
        future = {"event_ticker": "KXSB-27", "title": "Pro Football Champion", "markets": [{"ticker": "SB"}]}
        with patch("sports_skills.kalshi._connector._request", return_value={"events": [game, future], "cursor": ""}):
            found = search_markets({"params": {"sport": "nfl", "query": "Super Bowl moneyline"}})
            assert [m["ticker"] for m in found["data"]["markets"]] == ["SB"]
            found = search_markets({"params": {"sport": "nfl", "query": "Buffalo Bills moneyline"}})
            assert [m["ticker"] for m in found["data"]["markets"]] == ["G"]

    def test_a_team_query_returns_that_teams_future_not_every_teams(self):
        assert self._champion("nfl", "Buffalo Bills", "Pro Football Champion", "Arizona", "Buffalo", "Denver") == [
            "Buffalo"
        ]

    def test_a_team_and_a_title_together(self):
        events = [
            {
                "event_ticker": "KXMLB-27",
                "title": "2027 Pro Baseball Champion",
                "markets": [
                    {"ticker": t, "title": f"Will {t} win the 2027 Pro Baseball Championship?"}
                    for t in ("Seattle", "Los Angeles D")
                ],
            }
        ]
        with patch("sports_skills.kalshi._connector._request", return_value={"events": events, "cursor": ""}):
            data = search_markets({"params": {"sport": "mlb", "query": "Dodgers World Series"}})["data"]
        assert [m["ticker"] for m in data["markets"]] == ["Los Angeles D"]


class TestAFailedSeriesIsNotAnEmptyOne:
    """Kalshi refused one of a sport's lists and the search said "0 markets"."""

    @staticmethod
    def _search(query, refused):
        def reply(endpoint, params=None, ttl=0):
            if params["series_ticker"] == refused:
                return {"error": True, "status_code": 429, "message": "HTTP 429 from kalshi"}
            if params["series_ticker"] == "KXNBAGAME":
                return {
                    "events": [{"event_ticker": "G", "title": "Dallas vs Golden State", "markets": [{"ticker": "M"}]}]
                }
            return {"events": []}

        with patch("sports_skills.kalshi._connector._request", side_effect=reply):
            return search_markets({"params": {"sport": "nba", "query": query}})

    def test_nothing_found_while_a_list_failed_is_an_error(self):
        result = self._search("MVP", "KXNBAMVP")
        assert result["status"] is False
        assert "KXNBAMVP" in result["message"] and "429" in result["message"]

    def test_markets_found_while_a_list_failed_name_the_missing_list(self):
        result = self._search("Mavericks", "KXNBAMVP")
        assert result["status"] is True and result["data"]["count"] == 1
        assert result["data"]["failed_series"] == ["KXNBAMVP"]
        assert "failed_series" not in self._search("Mavericks", "none")["data"]

    def test_a_refused_request_is_sent_again(self):
        refused = urllib.error.HTTPError("http://x", 429, "Too Many", {}, None)
        answer = MagicMock()
        answer.__enter__.return_value.read.return_value = b"{}"
        with patch("sports_skills.kalshi._connector.time.sleep"):
            with patch("urllib.request.urlopen", side_effect=[refused, answer]) as sent:
                assert _live_http_fetch("http://x") == (b"{}", None)
            assert sent.call_count == 2
            with patch("urllib.request.urlopen", side_effect=[refused] * 3) as sent:
                assert _live_http_fetch("http://x")[1]["status_code"] == 429
            assert sent.call_count == 3


def test_each_sport_searches_the_series_kalshi_lists_its_games_in():
    """Checked against Kalshi's open events: KXNFL, KXCFB*, KXCBB* and KXUEFAGAME list nothing."""
    games = {
        "nfl": "KXNFLGAME",
        "cfb": "KXNCAAFGAME",
        "cbb": "KXNCAAMBGAME",
        "ucl": "KXUCLGAME",
        "laliga": "KXLALIGAGAME",
        "bundesliga": "KXBUNDESLIGAGAME",
        "seriea": "KXSERIEAGAME",
        "ligue1": "KXLIGUE1GAME",
    }
    for sport, series in games.items():
        assert series in KALSHI_SERIES[sport], sport
    champions = {"nfl": "KXSB", "cfb": "KXNCAAF", "cbb": "KXMARMAD", "epl": "KXPREMIERLEAGUE", "mls": "KXMLSCUP"}
    for sport, series in champions.items():
        assert series in KALSHI_SERIES[sport], sport
    listed = {ticker for tickers in KALSHI_SERIES.values() for ticker in tickers}
    assert not {t for t in listed if t == "KXNFL" or t.startswith(("KXCFB", "KXCBB", "KXUEFA"))}


class TestPartCentPrices:
    """Kalshi quotes long shots in tenths of a cent; a 6.6 cent bid was reported as 0."""

    @staticmethod
    def _bid(dollars):
        events = [{"event_ticker": "E", "title": "Champion", "markets": [{"ticker": "M", "yes_bid_dollars": dollars}]}]
        with patch("sports_skills.kalshi._connector._request", return_value={"events": events, "cursor": ""}):
            return search_markets({"params": {"sport": "cbb"}})["data"]["markets"][0]["yes_bid"]

    @pytest.mark.parametrize("dollars, cents", [("0.0660", 6.6), ("0.0040", 0.4), ("0.9950", 99.5), ("0.6700", 67)])
    def test_a_bid_keeps_its_tenths_of_a_cent(self, dollars, cents):
        assert self._bid(dollars) == cents

    @pytest.mark.parametrize("dollars", ["-0.01", "1.1", "NaN", "inf", None, ""])
    def test_what_is_not_a_price_stays_zero(self, dollars):
        assert self._bid(dollars) == 0


@pytest.mark.parametrize(
    "written, series",
    [
        ("serie-a", "KXSERIEAGAME"),
        ("Serie A", "KXSERIEAGAME"),
        ("la-liga", "KXLALIGAGAME"),
        ("premier-league", "KXEPLGAME"),
        ("champions-league", "KXUCLGAME"),
        ("ligue-1", "KXLIGUE1GAME"),
        ("soccer", "KXSERIEAGAME"),
        ("football", "KXPREMIERLEAGUE"),
        ("ncaab", "KXNCAAMBGAME"),
        ("college-football", "KXNCAAFGAME"),
    ],
)
def test_a_league_is_found_by_the_names_callers_write(written, series):
    asked = []

    def reply(endpoint, params=None, ttl=0):
        asked.append(params.get("series_ticker"))
        return {"events": []}

    with patch("sports_skills.kalshi._connector._request", side_effect=reply):
        search_markets({"params": {"sport": written, "query": "Inter"}})
    assert series in asked and None not in asked


def test_the_time_kalshi_edited_a_listing_is_not_passed_off_as_the_quote_time():
    """`updated_time` is Kalshi's "last non-trading metadata update": a live price read as three weeks old."""
    body = json.dumps({"markets": [{"ticker": "M", "updated_time": "2026-11-30T23:32:36Z"}]}).encode()
    with patch("sports_skills.kalshi._connector._http_fetch", return_value=(body, None)):
        market = get_markets({"params": {"series_ticker": "KXMARMAD-EDIT-TIME"}})["data"]["markets"][0]
    assert market == {"ticker": "M", "metadata_updated_time": "2026-11-30T23:32:36Z"}


class TestASearchReadsTheWholeListing:
    """A keyword search follows the cursor past its result limit, within a stated bound."""

    @staticmethod
    def _listing(monkeypatch, length, match_at, title="Furman vs Duke", endless=False, repeat=False):
        """Fake ``/events`` of ``length`` events, 200 a page; event ``match_at`` is titled ``title``."""
        import urllib.parse

        from sports_skills.kalshi import _connector as k

        asked = []

        def fetch(url, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            start = int(query.get("cursor", ["0"])[0])
            end = start + int(query["limit"][0])
            asked.append(start)
            events = [
                {
                    "event_ticker": f"E{i}",
                    "title": title
                    if i in (match_at if isinstance(match_at, range) else [match_at])
                    else "Other vs Other",
                    "markets": [{"ticker": f"E{i}-M"}],
                }
                for i in range(start, end if endless else min(end, length))
            ]
            more = endless or end < length
            cursor = "0" if repeat else str(end) if more else ""
            return json.dumps({"events": events, "cursor": cursor}).encode(), None

        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return asked

    def test_the_global_feed_is_read_past_the_result_limit(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        self._listing(monkeypatch, length=51, match_at=50)
        result = search_markets({"params": {"query": "Furman", "status": "settled"}})
        assert result["status"] is True
        assert result["message"] == "Found 1 markets"
        assert [m["ticker"] for m in result["data"]["markets"]] == ["E50-M"]

    def test_a_series_is_read_past_a_thousand_events(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        asked = self._listing(monkeypatch, length=1001, match_at=1000)
        result = search_markets({"params": {"series_ticker": "KXNCAAMBGAME", "query": "Furman"}})
        assert result["message"] == "Found 1 markets"
        assert asked == [0, 200, 400, 600, 800, 1000]

    def test_a_listing_past_the_bound_is_said_to_be_incomplete(self, monkeypatch):
        from sports_skills.kalshi._connector import _MAX_LISTING_PAGES, search_markets

        asked = self._listing(monkeypatch, length=0, match_at=-1, endless=True)
        result = search_markets({"params": {"series_ticker": "KXNCAAMBGAME", "query": "Furman"}})
        assert len(asked) == _MAX_LISTING_PAGES
        assert result["status"] is False
        assert "Found 0" not in result["message"]
        assert result["message"] == (
            "No match in the lists that answered; KXNCAAMBGAME stopped after 25 pages (5000 events)"
        )

    def test_a_match_inside_the_bound_is_returned_with_the_gap_said(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        self._listing(monkeypatch, length=0, match_at=3, endless=True)
        result = search_markets({"params": {"query": "Furman"}})
        assert result["status"] is True
        assert result["message"] == (
            "Found 1 markets; the listing is incomplete, all events stopped after 25 pages (5000 events)"
        )
        assert result["data"]["truncated_series"] == ["all events"]
        assert result["data"]["truncated_reasons"] == ["all events stopped after 25 pages (5000 events)"]

    def test_a_repeated_cursor_ends_the_read(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        asked = self._listing(monkeypatch, length=400, match_at=-1, repeat=True)
        result = search_markets({"params": {"series_ticker": "KXNCAAMBGAME", "query": "Furman"}})
        assert asked == [0, 0]
        assert result["status"] is False
        assert result["message"].endswith("KXNCAAMBGAME Kalshi repeated a page cursor")

    def test_the_limit_cuts_only_the_shown_matches_and_says_so(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        self._listing(monkeypatch, length=300, match_at=-1)
        result = search_markets({"params": {"series_ticker": "KXNCAAMBGAME", "query": "Other", "limit": 120}})
        assert result["data"]["count"] == 120
        assert result["message"] == "Found 120 markets (the first 120 of 300 matches)"
        assert "truncated_series" not in result["data"]

    def test_the_markets_text_search_finds_a_match_past_event_fifty(self, monkeypatch):
        from sports_skills.markets._connector import _search_kalshi

        self._listing(monkeypatch, length=400, match_at=range(60, 360))
        report = {}
        events = _search_kalshi("Furman", "cbb", report=report)
        assert [event["event_ticker"] for event in events] == [f"E{i}" for i in range(60, 360)]
        assert "incomplete" not in report

    def test_a_slate_without_a_query_is_read_past_a_thousand_events(self, monkeypatch):
        from sports_skills.markets._connector import _search_kalshi

        self._listing(monkeypatch, length=1001, match_at=1000)
        report = {}
        events = _search_kalshi("", "nba", report=report, series_ticker="KXNBAGAME", limit=1000)
        assert len(events) == 1001
        assert events[-1]["event_ticker"] == "E1000"
        assert "incomplete" not in report

    @staticmethod
    def _pages(monkeypatch, pages, series=None):
        """Fake ``/events``: ``pages[cursor]`` is (titles, next cursor); each event's ticker is its title.

        With ``series``, every other series is empty.
        """
        import urllib.parse

        from sports_skills.kalshi import _connector as k

        asked = []

        def fetch(url, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            cursor = query.get("cursor", [""])[0]
            asked.append(cursor)
            titles, after = pages[cursor] if series in (None, *query.get("series_ticker", [])) else ([], "")
            events = [{"event_ticker": t, "title": t, "markets": [{"ticker": f"{t}-M"}]} for t in titles]
            return json.dumps({"events": events, "cursor": after}).encode(), None

        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return asked

    def test_an_empty_page_that_carries_a_cursor_is_not_the_end(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        asked = self._pages(monkeypatch, {"": (["Other"], "a"), "a": ([], "b"), "b": (["Furman"], "")})
        result = search_markets({"params": {"query": "Furman"}})
        assert asked == ["", "a", "b"]
        assert result["message"] == "Found 1 markets"

    def test_todays_events_say_when_a_cursor_repeats(self, monkeypatch):
        from sports_skills.kalshi._connector import get_todays_events

        self._pages(monkeypatch, {"": (["A"], "a"), "a": (["B"], "b"), "b": (["C"], "a")}, series="KXNBAGAME")
        result = get_todays_events({"params": {"sport": "nba"}})
        assert (
            result["message"]
            == "Retrieved 3 NBA events; the listing is incomplete, KXNBAGAME Kalshi repeated a page cursor"
        )
        assert result["data"]["truncated_series"] == ["KXNBAGAME"]

    def test_a_repeated_cursor_never_returns_an_event_twice(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        self._pages(monkeypatch, {"": (["Furman"], "a"), "a": (["Furman"], "a")})
        result = search_markets({"params": {"query": "Furman"}})
        assert [m["ticker"] for m in result["data"]["markets"]] == ["Furman-M"]
        assert (
            result["message"] == "Found 1 markets; the listing is incomplete, all events Kalshi repeated a page cursor"
        )

    def test_the_retry_matches_the_pages_already_read(self, monkeypatch):
        from sports_skills.kalshi import _connector as k

        asked = self._listing(monkeypatch, length=401, match_at=400)
        monkeypatch.setattr(k, "_cache_get", lambda *args, **kwargs: None)  # a cache gone cold between tries
        result = k.search_markets({"params": {"series_ticker": "KXNCAAMBGAME", "query": "Furman game"}})
        assert result["message"] == "Found 1 markets"
        assert asked == [0, 200, 400]

    def test_one_page_budget_serves_every_list_and_the_retry(self, monkeypatch):
        from sports_skills.kalshi._connector import _SEARCH_PAGE_BUDGET, KALSHI_SERIES, search_markets

        asked = self._listing(monkeypatch, length=0, match_at=-1, endless=True)
        result = search_markets({"params": {"sport": "football", "query": "Furman game"}})
        assert len(KALSHI_SERIES["football"]) * 25 * 2 > len(asked) == _SEARCH_PAGE_BUDGET == 50
        assert result["status"] is False
        unread = [name for name in KALSHI_SERIES["football"][2:]]
        assert all(
            f"{name} not read past this call's budget of 50 requests (0 events)" in result["message"] for name in unread
        )

    def test_the_markets_text_search_says_when_the_cap_left_matches_out(self, monkeypatch):
        from sports_skills.markets._connector import _search_kalshi

        self._listing(monkeypatch, length=1100, match_at=-1)
        report = {}
        events = _search_kalshi("Other", "cbb", report=report)
        assert len(events) == 1000
        assert report["incomplete"] == "the first 1000 of 1100 matches"


class TestTheGameListIsReadWholeBeforeItIsFiltered:
    """Matching and resolving read the game series in full, not its first 200 events."""

    GAME = "KXNBAGAME-26DEC22DENBOS"

    @staticmethod
    def _games(monkeypatch, titles):
        """Fake ``/events``: ``titles`` maps each event ticker to its title, 200 a page."""
        import urllib.parse

        from sports_skills.kalshi import _connector as k

        listed = list(titles.items())
        asked = []

        def fetch(url, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            asked.append(query.get("series_ticker", [""])[0])
            start = int(query.get("cursor", ["0"])[0])
            end = start + int(query["limit"][0])
            events = [
                {
                    "event_ticker": t,
                    "title": title,
                    "markets": [{"ticker": f"{t}-BOS", "status": "active", "yes_bid": 50}],
                }
                for t, title in listed[start:end]
            ]
            return json.dumps({"events": events, "cursor": str(end) if end < len(listed) else ""}).encode(), None

        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return asked

    def test_match_markets_finds_game_two_hundred_and_one(self, monkeypatch):
        from sports_skills import markets, polymarket
        from sports_skills.markets import _connector as m

        others = {f"KXNBAGAME-26DEC21X{i:03d}": "Other vs Other" for i in range(200)}
        asked = self._games(monkeypatch, {**others, self.GAME: "Denver vs Boston"})
        poly = {"slug": "nba-den-bos-2026-12-22", "title": "Denver vs Boston"}
        monkeypatch.setattr(polymarket, "get_sports_events", lambda **kw: {"status": True, "data": {"events": [poly]}})
        monkeypatch.setattr(m, "_attach_other_venues", lambda *args: None)
        data = markets.match_markets(sport="nba", date="2026-12-22")["data"]
        assert [match["kalshi"]["event_ticker"] for match in data["matches"]] == [self.GAME]
        assert "warnings" not in data
        assert asked == ["KXNBAGAME", "KXNBAGAME"]  # its two pages, of the game series only

    @pytest.mark.parametrize(
        ("sport", "series"),
        [("epl", "KXEPLGAME"), ("worldcup", "KXWCGAME"), ("mls", "KXMLSGAME"), ("nba", "KXNBAGAME")],
    )
    def test_match_markets_asks_for_the_sports_own_game_series(self, sport, series, monkeypatch):
        """A series code that already ends in GAME was asked for as KXEPLGAMEGAME: nothing matched."""
        from sports_skills import markets, polymarket
        from sports_skills.markets import _connector as m

        game = f"{series}-26DEC22ABCDEF"
        asked = self._games(monkeypatch, {game: "Alpha vs Beta"})
        poly = {"slug": f"{sport}-abc-def-2026-12-22", "title": "Alpha vs Beta"}
        monkeypatch.setattr(polymarket, "get_sports_events", lambda **kw: {"status": True, "data": {"events": [poly]}})
        monkeypatch.setattr(m, "_attach_other_venues", lambda *args: None)
        result = markets.match_markets(sport=sport, date="2026-12-22")
        assert asked == [series]
        assert [match["kalshi"]["event_ticker"] for match in result["data"]["matches"]] == [game]
        assert result["message"] == f"Matched 1 game(s) across venues for {sport}."

    def test_the_resolver_reads_past_two_hundred_matches(self, monkeypatch):
        from datetime import datetime, timezone

        from sports_skills.markets._connector import _resolve_kalshi_game_market

        others = {f"KXNBAGAME-26DEC23BOSD{i:02d}": "Boston vs Dallas" for i in range(200)}
        self._games(monkeypatch, {self.GAME: "Denver vs Boston", **others})
        report = {}
        start = datetime(2026, 12, 22, 22, tzinfo=timezone.utc)
        home, away = {"abbrev": "BOS", "location": "Boston"}, {"abbrev": "DEN", "location": "Denver"}
        market = _resolve_kalshi_game_market("nba", home, away, start, report=report)
        assert market["ticker"] == f"{self.GAME}-BOS"
        assert report == {}


class TestCachedRepliesAreNotChanged:
    """A reader that wrote into a cached Kalshi reply changed the price the next search showed."""

    GAME = "KXNBAGAME-26DEC22DENLAL"
    PROPS = "KXNBAPTS-26DEC22DENLAL"
    TOTAL = "KXNBATOTAL-26DEC22DENLAL"

    @classmethod
    def _events(cls, series):
        if series == "KXNBAGAME":
            return [
                {
                    "event_ticker": cls.GAME,
                    "series_ticker": "KXNBAGAME",
                    "title": "Denver vs Los Angeles L",
                    "markets": [
                        {
                            "ticker": f"{cls.GAME}-{team}",
                            "event_ticker": cls.GAME,
                            "title": "Denver vs Los Angeles L Winner?",
                            "yes_sub_title": name,
                            "status": "active",
                            "yes_bid_dollars": bid,
                            "no_bid_dollars": f"{1 - float(bid) - 0.0050:.4f}",
                            "last_price_dollars": bid,
                            "volume_fp": "1200.00",
                        }
                        for team, name, bid in (("DEN", "Denver", "0.4500"), ("LAL", "Los Angeles L", "0.5300"))
                    ],
                }
            ]
        if series == "KXNBAPTS":
            return [
                {
                    "event_ticker": cls.PROPS,
                    "title": "Denver vs Los Angeles L: Points",
                    "markets": [
                        {
                            "ticker": f"{cls.PROPS}-LALLDONCIC77-35",
                            "event_ticker": cls.PROPS,
                            "title": "Luka Dončić: 35+ points",
                            "status": "active",
                            "yes_bid_dollars": "0.4660",
                            "no_bid_dollars": "0.5310",
                        }
                    ],
                }
            ]
        if series == "KXNBATOTAL":
            return [
                {
                    "event_ticker": cls.TOTAL,
                    "title": "Denver vs Los Angeles L: Total Points",
                    "markets": [
                        {
                            "ticker": f"{cls.TOTAL}-230",
                            "event_ticker": cls.TOTAL,
                            "title": "Denver vs Los Angeles L: Over 230.5 points?",
                            "status": "active",
                            "yes_bid_dollars": "0.4970",
                            "no_bid_dollars": "0.4930",
                        }
                    ],
                }
            ]
        return []

    @classmethod
    def _kalshi_http(cls, url):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "/series/" in url:
            return json.dumps({"series": {"fee_type": "quadratic", "fee_multiplier": 1}}).encode(), None
        if "/markets/orderbooks" in url:
            tickers = ",".join(query.get("tickers", [])).split(",")
            books = [{"ticker": t, "orderbook_fp": {"no_dollars": [["0.5100", "100"]]}} for t in tickers if t]
            return json.dumps({"orderbooks": books}).encode(), None
        events = cls._events((query.get("series_ticker") or [""])[0])
        return json.dumps({"events": events, "cursor": ""}).encode(), None

    @staticmethod
    def _espn_http(url, *args, **kwargs):
        sides = [
            {"homeAway": "home", "team": {"displayName": "Los Angeles Lakers", "abbreviation": "LAL", "id": "13"}},
            {"homeAway": "away", "team": {"displayName": "Denver Nuggets", "abbreviation": "DEN", "id": "7"}},
        ]
        game = {
            "id": "401810001",
            "competitions": [
                {
                    "date": "2026-12-23T03:30Z",
                    "competitors": sides,
                    "odds": [{"moneyline": {"home": {"close": {"odds": "-120"}}, "away": {"close": {"odds": "+100"}}}}],
                    "status": {"type": {"name": "STATUS_SCHEDULED"}},
                }
            ],
        }
        return json.dumps({"events": [game]}).encode(), None

    READERS = {
        "search_markets": lambda kalshi, markets: kalshi.search_markets(sport="nba", query="Luka Doncic"),
        "get_todays_events": lambda kalshi, markets: kalshi.get_todays_events(sport="nba", limit=200),
        "board": lambda kalshi, markets: markets.get_todays_markets(sport="nba", date="2026-12-22", view="board"),
        "game lines": lambda kalshi, markets: markets.get_game_lines(sport="nba", line="total"),
        "player props": lambda kalshi, markets: markets.get_player_props(sport="nba", stat="points"),
        "value scan": lambda kalshi, markets: markets.scan_ev(sport="nba", date="2026-12-22"),
    }

    @pytest.mark.parametrize("shared", ["on", "off"])
    @pytest.mark.parametrize("reader", list(READERS))
    def test_a_reader_leaves_the_cached_reply_as_stored(self, reader, shared, monkeypatch, tmp_path):
        import copy

        from sports_skills import _espn_base, _shared_cache, kalshi, markets
        from sports_skills.kalshi import _connector as k
        from sports_skills.polymarket import _connector as pm

        if shared == "on":
            monkeypatch.delenv("SPORTS_SKILLS_SHARED_CACHE", raising=False)
            monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
        else:
            monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(_shared_cache, "_decoded", {})
        monkeypatch.setattr(k, "_http_fetch", self._kalshi_http)
        monkeypatch.setattr(_espn_base, "_http_fetch", self._espn_http)
        monkeypatch.setattr(pm, "_gamma_request", lambda *args, **kwargs: [])
        stored = {}
        original_set = k._cache_set

        def remember(key, value, ttl=300):
            stored[key] = copy.deepcopy(value)
            original_set(key, value, ttl)

        monkeypatch.setattr(k, "_cache_set", remember)

        def cached(key):
            if shared == "on":
                k._cache.clear()  # the next read comes from the shared cache's decoded value
            return k._cache_get(key)

        for _ in range(2):
            self.READERS[reader](kalshi, markets)
            assert stored, "the reader read no Kalshi reply"
            for key, snapshot in stored.items():
                assert cached(key) == snapshot, key


def _kalshi_http(events_for, fail=None):
    """A stand-in for ``_http_fetch``: ``events_for(url)`` is the events page, ``fail(url)`` an error."""

    def fetch(url):
        if fail and fail(url):
            return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
        return json.dumps(events_for(url)).encode(), None

    return fetch


class TestCachedPricesStayExact:
    """After get_todays_events, a search read the cached rows it had rounded: 6.6 93.1 became 7 93."""

    EVENT = {
        "event_ticker": "KXNBAPTS-26DEC22DENLAL",
        "title": "Denver vs Los Angeles L: Points",
        "markets": [
            {
                "ticker": "M",
                "title": "Luka Dončić: 35+ points",
                "status": "active",
                "yes_bid_dollars": "0.0660",
                "no_bid_dollars": "0.9310",
            }
        ],
    }

    @pytest.mark.parametrize("shared", ["on", "off"])
    def test_a_search_after_the_slate_shows_the_exact_bids(self, shared, monkeypatch, tmp_path):
        from sports_skills import _shared_cache, kalshi
        from sports_skills.kalshi import _connector as k

        if shared == "on":
            monkeypatch.delenv("SPORTS_SKILLS_SHARED_CACHE", raising=False)
            monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
        else:
            monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(_shared_cache, "_decoded", {})
        page = {"events": [self.EVENT]}
        monkeypatch.setattr(k, "_http_fetch", _kalshi_http(lambda url: page if "KXNBAPTS" in url else {"events": []}))

        def read(reader, **params):
            if shared == "on":
                k._cache.clear()  # each reader gets the shared cache's one decoded reply
            return reader(sport="nba", **params)

        def bids():
            market = read(kalshi.search_markets, query="Luka Doncic")["data"]["markets"][0]
            return market["yes_bid"], market["no_bid"]

        assert bids() == (6.6, 93.1)
        read(kalshi.get_todays_events, limit=200)
        assert bids() == (6.6, 93.1)


class TestALaterPageThatFailsIsNotAnEmptyList:
    """Page 2 of a list failed and the search said "Found 0 markets"."""

    @staticmethod
    def _search(params, first_page):
        def page(url):
            return first_page if "KXNCAAMBGAME" in url or "series_ticker" not in url else {"events": []}

        with (
            patch("sports_skills.kalshi._connector._cache", {}),
            patch(
                "sports_skills.kalshi._connector._http_fetch",
                _kalshi_http(page, fail=lambda url: "cursor=" in url),
            ),
        ):
            return search_markets({"params": params})

    def test_nothing_matched_while_a_page_failed_is_an_error(self):
        first = {"events": [{"event_ticker": "X", "title": "Other", "markets": []}], "cursor": "more"}
        result = self._search({"sport": "cbb", "query": "Furman"}, first)
        assert result["status"] is False
        assert "KXNCAAMBGAME (after its first page)" in result["message"] and "503" in result["message"]

    def test_a_match_on_the_pages_read_is_returned_and_marked_incomplete(self):
        first = {
            "events": [
                {"event_ticker": "G", "title": "Furman vs Wofford", "markets": [{"ticker": "M", "status": "active"}]}
            ],
            "cursor": "more",
        }
        result = self._search({"sport": "cbb", "query": "Furman"}, first)
        assert result["status"] is True and result["data"]["count"] == 1
        assert result["data"]["partial_series"] == ["KXNCAAMBGAME"]
        assert "incomplete" in result["message"] and "503" in result["message"]

    def test_the_whole_listing_read_in_part_says_so(self):
        first = {
            "events": [{"event_ticker": "G", "title": "Furman vs Wofford", "markets": [{"ticker": "M"}]}],
            "cursor": "more",
        }
        result = self._search({"query": "Furman"}, first)
        assert result["status"] is True and result["data"]["partial_series"] == ["all events"]
        assert self._search({"query": "Wofford Terriers"}, first)["status"] is False


def _use_cache(shared, monkeypatch, tmp_path):
    """The shared cache on (in a temp dir) or off, with every cache empty."""
    from sports_skills import _shared_cache
    from sports_skills.kalshi import _connector as k

    if shared == "on":
        monkeypatch.delenv("SPORTS_SKILLS_SHARED_CACHE", raising=False)
        monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    else:
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(_shared_cache, "_decoded", {})


def _scramble(value):
    """What a caller may do with its answer: change every value in it."""
    if isinstance(value, dict):
        for key in list(value):
            if isinstance(value[key], (dict, list)):
                _scramble(value[key])
            else:
                value[key] = 99
    elif isinstance(value, list):
        for item in value:
            _scramble(item)
        value.append(99)


class TestEveryKalshiCommandHandsOutACopy:
    """A reader or its caller could write into the cached reply the next caller reads.

    Every command in the CLI's Kalshi table is called, so a new reader is covered without being listed here.
    """

    MARKET = {
        "ticker": "KXNBAPTS-26DEC22DENLAL-LALLDONCIC77-35",
        "event_ticker": "KXNBAPTS-26DEC22DENLAL",
        "title": "Luka Dončić: 35+ points",
        "status": "active",
        "yes_bid_dollars": "0.0660",
        "no_bid_dollars": "0.9310",
        "last_price_dollars": "0.0700",
        "volume_fp": "10.00",
    }
    EVENT = {
        "event_ticker": "KXNBAPTS-26DEC22DENLAL",
        "series_ticker": "KXNBAPTS",
        "title": "Denver vs Los Angeles L: Points",
        "markets": [MARKET],
    }
    ARGS = {
        "series_ticker": "KXNBAPTS",
        "event_ticker": "KXNBAPTS-26DEC22DENLAL",
        "ticker": MARKET["ticker"],
        "sport": "nba",
        "start_ts": 1766400000,
        "end_ts": 1766403600,
        "period_interval": 60,
    }

    @classmethod
    def _reply(cls, url):
        reply = {
            "events": [cls.EVENT],
            "event": cls.EVENT,
            "markets": [cls.MARKET],
            "market": cls.MARKET,
            "series": [{"ticker": "KXNBAPTS", "tags": ["Basketball"]}],
            "orderbook": {"yes": [[6, 10]], "no": [[93, 10]]},
            "trades": [{"ticker": cls.MARKET["ticker"], "yes_price": 7}],
            "candlesticks": [{"end_period_ts": 1766403600, "price": {"close": 7}}],
            "exchange_active": True,
            "trading_active": True,
            "schedule": {"standard_hours": []},
            "tags_by_categories": {"Sports": ["Basketball"]},
            "filters_by_sports": {"Basketball": {}},
            "cursor": "",
        }
        return json.dumps(reply).encode(), None

    COMMANDS = sorted(__import__("sports_skills.cli", fromlist=["_REGISTRY"])._REGISTRY["kalshi"].items())

    @pytest.mark.parametrize("shared", ["on", "off"])
    @pytest.mark.parametrize("name, spec", COMMANDS, ids=[name for name, _ in COMMANDS])
    def test_the_cached_reply_is_unchanged_by_the_reader_and_its_caller(
        self, name, spec, shared, monkeypatch, tmp_path
    ):
        import copy

        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        _use_cache(shared, monkeypatch, tmp_path)
        monkeypatch.setattr(k, "_http_fetch", self._reply)
        stored = {}
        original_set = k._cache_set

        def remember(key, value, ttl=300):
            stored[key] = copy.deepcopy(value)
            original_set(key, value, ttl)

        monkeypatch.setattr(k, "_cache_set", remember)
        series = copy.deepcopy(k.KALSHI_SERIES)
        args = {param: self.ARGS[param] for param in spec.get("required", [])}
        for _ in range(2):  # the second call reads the cached replies
            if shared == "on":
                k._cache.clear()  # read the shared cache's one decoded reply
            _scramble(getattr(kalshi, name)(**args))
            for key, snapshot in stored.items():
                if shared == "on":
                    k._cache.clear()
                assert k._cache_get(key) == snapshot, key
        assert series == k.KALSHI_SERIES, "the answer shared the series table"
        assert stored or name == "get_sports_config", "the command read no Kalshi reply"


class TestACallerCannotChangeTheNextAnswer:
    """A caller that changed its get_events answer changed the price the next search showed: 6.6, then 99."""

    @pytest.mark.parametrize("shared", ["on", "off"])
    def test_a_changed_get_events_answer_leaves_the_search_price(self, shared, monkeypatch, tmp_path):
        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        _use_cache(shared, monkeypatch, tmp_path)
        page = (
            b'{"events":[{"event_ticker":"X","title":"Denver","markets":[{"ticker":"M","yes_bid_dollars":"0.0660"}]}]}'
        )
        monkeypatch.setattr(k, "_http_fetch", lambda url: (page if "KXNBAPTS" in url else b"{}", None))

        def price():
            return kalshi.search_markets(sport="nba", query="Denver")["data"]["markets"][0]["yes_bid"]

        assert price() == 6.6
        r = kalshi.get_events(status="open", series_ticker="KXNBAPTS", limit=200, with_nested_markets=True)
        r["data"]["events"][0]["markets"][0]["yes_bid"] = 99
        assert price() == 6.6


class TestTheSlateSaysWhatItCouldNotRead:
    """get_todays_events dropped a list that failed after its first page, and said nothing."""

    EVENT = {
        "event_ticker": "KXNCAAFGAME-26DEC22MICHUGA",
        "title": "Michigan vs Georgia",
        "markets": [{"ticker": "KXNCAAFGAME-26DEC22MICHUGA-MICH", "title": "Michigan", "status": "active"}],
    }

    @classmethod
    def _http(cls, url):
        if "cursor=" in url:
            return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
        if "KXNCAAFSPREAD" in url:
            return None, {"error": True, "status_code": 429, "message": "HTTP 429"}
        if "KXNCAAFGAME" in url:
            return json.dumps({"events": [cls.EVENT], "cursor": "p2"}).encode(), None
        return b'{"events": []}', None

    @pytest.fixture(autouse=True)
    def _stub(self, monkeypatch):
        from sports_skills.kalshi import _connector as k

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", self._http)

    def test_the_slate_names_the_lists_it_read_in_part_or_not_at_all(self):
        from sports_skills import kalshi

        result = kalshi.get_todays_events(sport="cfb", limit=200)
        assert result["status"] is True and result["data"]["count"] == 1
        assert result["data"]["failed_series"] == ["KXNCAAFSPREAD"]
        assert result["data"]["partial_series"] == ["KXNCAAFGAME"]
        assert "incomplete" in result["message"]

    @pytest.mark.parametrize("reader", ["search_markets", "get_todays_events"])
    def test_each_list_is_named_with_its_own_error(self, reader):
        from sports_skills import kalshi

        params = {"query": "Michigan"} if reader == "search_markets" else {"limit": 200}
        message = getattr(kalshi, reader)(sport="cfb", **params)["message"]
        assert "KXNCAAFSPREAD failed: HTTP 429" in message
        assert "KXNCAAFGAME (after its first page) failed: HTTP 503" in message


class TestEveryWrapperSaysTheListingIsIncomplete:
    """The markets commands dropped the note that a Kalshi list was read only in part."""

    @staticmethod
    def _kalshi_http(url):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "cursor" in query:
            return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
        if "/events" not in url:
            return TestCachedRepliesAreNotChanged._kalshi_http(url)
        series = (query.get("series_ticker") or [""])[0]
        events = TestCachedRepliesAreNotChanged._events(series)
        if series == "KXEPLGAME":
            ticker = "KXEPLGAME-26DEC26ARSCHE"
            market = {"ticker": f"{ticker}-ARS", "event_ticker": ticker, "title": "Arsenal", "status": "active"}
            events = [{"event_ticker": ticker, "title": "Arsenal vs Chelsea", "markets": [market]}]
        return json.dumps({"events": events, "cursor": "more" if events else ""}).encode(), None

    WRAPPERS = {
        "get_sport_markets": lambda markets: markets.get_sport_markets(sport="nba"),
        "football markets": lambda markets: markets.get_sport_markets(sport="football"),
        "match_markets": lambda markets: markets.match_markets(sport="nba"),
        "board": lambda markets: markets.get_todays_markets(sport="nba", date="2026-12-22", view="board"),
        "compare_odds": lambda markets: markets.compare_odds(sport="nba", event_id="401810001"),
        "value scan": lambda markets: markets.scan_ev(sport="nba", date="2026-12-22"),
        "game lines": lambda markets: markets.get_game_lines(sport="nba", line="total"),
        "player props": lambda markets: markets.get_player_props(sport="nba", stat="points"),
    }

    @pytest.mark.parametrize("wrapper", list(WRAPPERS))
    def test_the_partial_read_reaches_the_answer(self, wrapper, monkeypatch):
        from sports_skills import _espn_base, markets
        from sports_skills.kalshi import _connector as k
        from sports_skills.polymarket import _connector as pm
        from sports_skills.prophetx import _connector as px

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", self._kalshi_http)

        def espn(url, *args, **kwargs):
            raw, err = TestCachedRepliesAreNotChanged._espn_http(url)
            if "summary" in url:  # one game's page: its header carries the scoreboard entry
                game = json.loads(raw)["events"][0]
                return json.dumps({"header": {"id": game["id"], "competitions": game["competitions"]}}).encode(), err
            return raw, err

        monkeypatch.setattr(_espn_base, "_http_fetch", espn)
        monkeypatch.setattr(pm, "_gamma_request", lambda *args, **kwargs: [])
        monkeypatch.setattr(px, "_backoff", lambda *args, **kwargs: None)  # ProphetX is offline here: no waits
        result = self.WRAPPERS[wrapper](markets)
        assert "(after its first page) failed: HTTP 503" in json.dumps(result, ensure_ascii=False), result

    @pytest.mark.parametrize("wrapper", ["match_markets", "board", "value scan"])
    def test_the_partial_read_is_said_in_the_message(self, wrapper, monkeypatch):
        """The board, the scan and the match said the cut only in data."""
        self.test_the_partial_read_reaches_the_answer(wrapper, monkeypatch)
        from sports_skills import markets

        result = self.WRAPPERS[wrapper](markets)
        assert "KXNBAGAME (after its first page) failed: HTTP 503" in result["message"], result["message"]

    def test_a_line_count_from_a_list_read_in_part_says_so_in_the_message(self, monkeypatch):
        from sports_skills import markets
        from sports_skills.kalshi import _connector as k

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", self._kalshi_http)
        message = markets.get_player_props(sport="nba", stat="points")["message"]
        assert message.startswith("1 of the 1 open Kalshi player lines returned.")
        assert "The listing is incomplete: points lines were read only in part" in message
        message = markets.get_game_lines(sport="nba", line="total")["message"]
        assert message.startswith("1 of the 1 open Kalshi lines returned:")
        assert "The listing is incomplete: total lines were read only in part" in message


class TestAnEventServedTwiceKeepsEveryMarket:
    """The same event on two pages, or in two series, kept only its first copy's markets."""

    @staticmethod
    def _serve(monkeypatch, markets_for):
        """``markets_for(series, page)``: the market names of event E there; one more page after page 0."""
        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        def fetch(url):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            series, page = query.get("series_ticker", [""])[0], int(query.get("cursor", ["0"])[0])
            names = markets_for(series, page)
            event = {
                "event_ticker": "E",
                "title": "Other",
                "markets": [
                    {"ticker": f"E-{n}", "title": n, "status": "active", "yes_bid_dollars": "0.5250"} for n in names
                ],
            }
            return json.dumps({"events": [event] if names else [], "cursor": "" if page else "1"}).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return kalshi, k

    def test_a_market_on_the_second_copy_of_an_event_is_found(self, monkeypatch):
        import copy

        kalshi, k = self._serve(monkeypatch, lambda series, page: ["Furman"] if page else ["Other"])
        result = kalshi.search_markets(query="Furman")
        assert [m["ticker"] for m in result["data"]["markets"]] == ["E-Furman"]
        pages = copy.deepcopy(k._cache)
        assert kalshi.search_markets(query="Other")["data"]["count"] == 2  # the title matches both markets
        assert k._cache == pages  # the merge made a new event; no cached page changed

    def test_a_market_in_another_series_copy_of_an_event_is_found(self, monkeypatch):
        kalshi, k = self._serve(
            monkeypatch, lambda series, page: [] if page else ["Furman" if series == "KXNBAGAME" else "Other"]
        )
        result = kalshi.search_markets(query="Furman", sport="nba")
        assert [m["ticker"] for m in result["data"]["markets"]] == ["E-Furman"]

    def test_todays_events_keep_both_copies_markets(self, monkeypatch):
        kalshi, k = self._serve(
            monkeypatch, lambda series, page: [] if series != "KXNBAGAME" else ["Furman" if page else "Other"]
        )
        events = kalshi.get_todays_events(sport="nba", limit=1000)["data"]["events"]
        assert [[m["ticker"] for m in event["markets"]] for event in events] == [["E-Other", "E-Furman"]]


class TestOnePublicCallSpendsOnePageBudget:
    """A props or lines call read 125 pages through five budgets of 50."""

    @staticmethod
    def _endless(monkeypatch):
        from sports_skills.kalshi import _connector as k

        asked = []

        def fetch(url):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            series, page = query.get("series_ticker", [""])[0], int(query.get("cursor", ["0"])[0])
            asked.append(series)
            ticker = f"{series}-26DEC22DENLAL{page}"
            market = {"ticker": f"{ticker}-1", "title": "Nikola Jokic: 25+ points", "status": "active"}
            event = {"event_ticker": ticker, "title": "Denver vs Los Angeles L: Points", "markets": [market]}
            return json.dumps({"events": [event], "cursor": str(page + 1)}).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return asked

    def test_every_read_of_one_call_shares_fifty_pages(self, monkeypatch):
        from sports_skills import markets

        asked = self._endless(monkeypatch)
        result = markets.get_player_props(sport="nba")
        assert len(asked) == 50
        assert "not read past this call's budget of 50 requests" in result["message"]

    def test_the_game_winner_list_is_read_first(self, monkeypatch):
        from sports_skills import kalshi

        asked = self._endless(monkeypatch)
        result = kalshi.search_markets(sport="nba", query="Furman")
        assert asked[:25] == ["KXNBAGAME"] * 25
        assert "KXNBAGAME" not in result["message"].split("not read past")[0].split(";")[-1]
        assert "KXNBA not read past" not in result["message"]


class TestEsportsListsThatFailAreSaid:
    """A failed esports list was skipped: an outage read as "Retrieved 0 esports markets"."""

    @staticmethod
    def _odds(monkeypatch, answers):
        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        def fetch(url):
            market = {"ticker": "CS1", "title": "A vs B", "last_price_dollars": "0.51", "status": "open"}
            if "KXCS2GAME" in url and answers:
                return json.dumps({"markets": [market]}).encode(), None
            return None, {"error": True, "status_code": 503, "message": "HTTP 503"}

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return kalshi.get_esports_odds()

    def test_every_list_failing_is_an_error(self, monkeypatch):
        result = self._odds(monkeypatch, answers=False)
        assert result["status"] is False and "KXLOLGAME failed: HTTP 503" in result["message"]

    @staticmethod
    def _pages(monkeypatch, pages):
        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        def fetch(url):
            cursor = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("cursor", [""])[0]
            if pages[cursor] is None:
                return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
            return json.dumps(pages[cursor]).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        return kalshi.get_esports_odds(game="cs2")

    def test_an_empty_page_that_carries_a_cursor_is_not_the_end(self, monkeypatch):
        market = {"ticker": "CS1", "title": "A vs B", "last_price_dollars": "0.51", "status": "open"}
        result = self._pages(monkeypatch, {"": {"markets": [], "cursor": "1"}, "1": {"markets": [market]}})
        assert result["message"] == "Retrieved 1 esports markets"
        assert [m["ticker"] for m in result["data"]["markets"]] == ["CS1"]

    def test_a_cursor_that_repeats_is_said(self, monkeypatch):
        result = self._pages(
            monkeypatch, {"": {"markets": [], "cursor": "more"}, "more": {"markets": [], "cursor": "more"}}
        )
        assert (
            result["message"]
            == "Retrieved 0 esports markets; the listing is incomplete, KXCS2GAME Kalshi repeated a page cursor"
        )
        assert result["data"]["truncated_series"] == ["KXCS2GAME"]

    def test_a_list_that_failed_is_named_beside_the_markets_read(self, monkeypatch):
        result = self._odds(monkeypatch, answers=True)
        assert result["status"] is True and result["data"]["count"] == 1
        assert result["data"]["failed_series"] == ["KXLOLGAME", "KXDOTA2GAME"]
        assert "the listing is incomplete" in result["message"]

    def test_a_second_page_that_failed_keeps_the_first(self, monkeypatch):
        market = {"ticker": "CS1", "title": "A vs B", "last_price_dollars": "0.51", "status": "open"}
        result = self._pages(monkeypatch, {"": {"markets": [market], "cursor": "next"}, "next": None})
        assert result["status"] is True
        assert [m["ticker"] for m in result["data"]["markets"]] == ["CS1"]
        assert result["data"]["partial_series"] == ["KXCS2GAME"]
        assert result["message"].endswith(
            "the listing is incomplete, KXCS2GAME (after its first page) failed: HTTP 503"
        )


class TestASlateOfGamesReadsEachPageOnce:
    """Every game of a board spent the budget again on pages already read: game 51 was dropped."""

    @staticmethod
    def _slate(monkeypatch, sport, size, pages=1, cursor_loops=False, listed_from=0, fails=False):
        import string

        from sports_skills import polymarket
        from sports_skills.kalshi import _connector as k
        from sports_skills.markets import _connector as m

        series = m._kalshi_game_series(sport)
        games, events, sent = [], [], []
        for i in range(size):
            pair = string.ascii_uppercase[i // 26] + string.ascii_uppercase[i % 26]
            away, home = "A" + pair, "B" + pair
            game = _scheduled_game(sport, away, "Away " + pair, home, "Home " + pair, "2026-12-22T19:00Z")
            game["event_id"] = str(10000 + i)
            games.append(game)
            if i >= listed_from:
                ticker = f"{series}-26DEC22{away}{home}"
                sides = [
                    {"ticker": f"{ticker}-{s}", "title": f"{s} wins", "status": "active", "yes_bid_dollars": "0.53",
                     "no_bid_dollars": "0.47"}
                    for s in (away, home)
                ]
                events.append({"event_ticker": ticker, "title": f"{away} vs {home}", "markets": sides})

        def fetch(url):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            name, page = query.get("series_ticker", [""])[0], int(query.get("cursor", ["0"])[0])
            sent.append(name)
            if fails:
                return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
            if cursor_loops:
                return json.dumps({"events": events if name == series else [], "cursor": "1"}).encode(), None
            listed = events if name == series and page == pages - 1 else []
            return json.dumps({"events": listed, "cursor": str(page + 1) if page + 1 < pages else ""}).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        monkeypatch.setattr(m, "_fetch_all_schedules", lambda *a, **kw: (games, []))
        monkeypatch.setattr(m, "_fetch_schedule", lambda *a, **kw: games)
        monkeypatch.setattr(m, "_find_poly_game_market", lambda *a, **kw: (None, "", False))
        monkeypatch.setattr(m, "_attach_other_venues", lambda *a: None)
        monkeypatch.setattr(polymarket, "get_sports_events", lambda **kw: {"status": True, "data": {"events": []}})
        return games, sent

    @pytest.mark.parametrize(
        ("sport", "size", "pages", "listed_from", "priced"),
        [
            ("cbb", 51, 1, 0, 51),
            ("cbb", 18, 3, 0, 18),
            ("nba", 6, 1, 5, 1),
        ],
    )
    def test_every_game_is_priced_from_the_pages_read(self, sport, size, pages, listed_from, priced, monkeypatch):
        from sports_skills import markets

        _games, sent = self._slate(monkeypatch, sport, size, pages, listed_from=listed_from)
        result = markets.get_todays_markets(sport=sport, date="2026-12-22", view="board")
        assert len(result["data"]["moneyline_board"]) == priced
        assert "warnings" not in result["data"]
        assert len(sent) == len(set(sent)) * pages  # each page of each list asked for once

    @pytest.mark.parametrize("wrapper", ["match", "board", "value scan", "arbitrage scan"])
    def test_a_cut_that_left_no_match_is_said_in_the_message(self, wrapper, monkeypatch):
        from sports_skills import markets

        games, _sent = self._slate(monkeypatch, "nba", 1, cursor_loops=True, listed_from=1)
        games[0]["status"] = "not_started"
        call = {
            "match": lambda: markets.match_markets(sport="nba", date="2026-12-22"),
            "board": lambda: markets.get_todays_markets(sport="nba", date="2026-12-22", view="board"),
            "value scan": lambda: markets.scan_ev(sport="nba", date="2026-12-22"),
            "arbitrage scan": lambda: markets.scan_arbitrage(sport="nba", date="2026-12-22"),
        }[wrapper]
        message = call()["message"]
        assert "Kalshi listing read only in part: KXNBAGAME Kalshi repeated a page cursor" in message
        assert message.count("KXNBAGAME Kalshi repeated a page cursor") == 1

    def test_a_gap_shared_by_two_games_is_said_once(self, monkeypatch):
        from sports_skills import markets

        games, _sent = self._slate(monkeypatch, "nba", 2, cursor_loops=True, listed_from=2)
        message = markets.get_todays_markets(sport="nba", date="2026-12-22", view="board")["message"]
        assert message.count("KXNBAGAME Kalshi repeated a page cursor") == 1

    def test_a_listing_that_failed_is_said_in_the_message(self, monkeypatch):
        from sports_skills import markets

        self._slate(monkeypatch, "nba", 2, fails=True)
        message = markets.get_todays_markets(sport="nba", date="2026-12-22", view="board")["message"]
        assert message.count("Kalshi could not be read: ") == 1
        assert "HTTP 503" in message

    def test_the_match_warning_says_the_gap_once(self, monkeypatch):
        from sports_skills import markets

        self._slate(monkeypatch, "nba", 2, cursor_loops=True)
        warnings = markets.match_markets(sport="nba", date="2026-12-22")["data"]["warnings"]
        assert warnings == ["Kalshi listing is incomplete: KXNBAGAME Kalshi repeated a page cursor"]


def _every_kalshi_sport():
    from sports_skills.markets._connector import KALSHI_SERIES

    return sorted(KALSHI_SERIES)


@pytest.mark.parametrize("sport", _every_kalshi_sport())
def test_the_game_series_is_one_the_sport_lists(sport, monkeypatch):
    """KXEPLGAME, KXMLSGAME and KXWCGAME were checked as ...GAMEGAME: every valid ticker refused."""
    from sports_skills.kalshi._connector import KALSHI_SERIES as listed
    from sports_skills.markets import _connector as m

    series = m._kalshi_game_series(sport)
    assert series in listed[sport] and series.endswith("GAME")
    identity = {
        "sport": sport,
        "dates": ["2026-12-22"],
        "home": {"abbreviation": "BAA", "name": "Home"},
        "away": {"abbreviation": "AAA", "name": "Away"},
        "ambiguous_start": False,
        "repeat_matchup": False,
    }
    reason = m._kalshi_ticker_identity(f"{series}-26DEC22AAABAA-AAA", sport, identity, "away")
    assert "full-game winner market" not in reason

    asked = []
    monkeypatch.setattr(m, "_kalshi_game_search", lambda series_ticker, *a, **kw: asked.append(series_ticker) or [])
    m._resolve_kalshi_game_market(
        sport, {"abbrev": "BAA", "location": "Home"}, {"abbrev": "AAA", "location": "Away"}, None
    )
    assert asked and set(asked) == {series}


def test_a_market_on_two_pages_keeps_the_later_price(monkeypatch):
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    def fetch(url):
        later = "cursor=" in url
        ticker = "KXNBAGAME-26DEC22AAABAA"
        market = {"ticker": f"{ticker}-AAA", "title": "AAA wins", "status": "active"}
        market["yes_bid_dollars"] = "0.7700" if later else "0.1100"
        event = {"event_ticker": ticker, "title": "AAA vs BAA", "markets": [market]}
        return json.dumps({"events": [event], "cursor": "" if later else "1"}).encode(), None

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", fetch)
    found = kalshi.search_markets(query="AAA")["data"]["markets"]
    assert [(m["ticker"], m["yes_bid"]) for m in found] == [("KXNBAGAME-26DEC22AAABAA-AAA", 77)]


class TestEveryAnswerSaysWhatKalshiLeftUnread:
    """An answer built on a Kalshi list read in part was cached, and some said nothing of it."""

    LOOP = True

    @classmethod
    def _kalshi_http(cls, url):
        if urllib.parse.urlsplit(url).path.endswith("/markets") and "status=settled" in url:  # a day's results
            market = {"ticker": "KXNBAGAME-26DEC15DENLAL-DEN", "event_ticker": "KXNBAGAME-26DEC15DENLAL"}
            market.update(result="yes", status="finalized", close_time="2026-12-16T06:00:00Z")
            return json.dumps({"markets": [market], "cursor": "loop" if cls.LOOP else ""}).encode(), None
        if "/events" not in url:
            return TestCachedRepliesAreNotChanged._kalshi_http(url)
        path = urllib.parse.urlsplit(url).path
        if not path.endswith("/events"):  # one event, by its ticker
            event = TestCachedRepliesAreNotChanged._events(path.rsplit("/", 1)[1].split("-")[0])[0]
            return json.dumps({"event": event, "markets": event["markets"]}).encode(), None
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        events = TestCachedRepliesAreNotChanged._events((query.get("series_ticker") or [""])[0])
        return json.dumps({"events": events, "cursor": "loop" if cls.LOOP else ""}).encode(), None

    @staticmethod
    def _summary(event_id):
        side = {"home": ("Los Angeles Lakers", "Lakers", "LAL"), "away": ("Denver Nuggets", "Nuggets", "DEN")}
        return {
            "status": True,
            "data": {
                "game_info": {"id": event_id, "date": "2026-12-23T03:30Z", "status": "STATUS_SCHEDULED"},
                "competitors": [
                    {"home_away": key, "team": {"name": name, "nickname": nick, "abbreviation": abbr}}
                    for key, (name, nick, abbr) in side.items()
                ],
                "odds": [{"home_team_odds": {"money_line": -120}, "away_team_odds": {"money_line": 100}}],
            },
        }

    @staticmethod
    def _espn_http(url, *args, **kwargs):
        if "dates=20261215" in url:  # a week before, finished
            sides = [
                {"homeAway": "home", "winner": False, "score": "99",
                 "team": {"displayName": "Los Angeles Lakers", "abbreviation": "LAL", "id": "13"}},
                {"homeAway": "away", "winner": True, "score": "104",
                 "team": {"displayName": "Denver Nuggets", "abbreviation": "DEN", "id": "7"}},
            ]
            status = {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}}
            competition = {"date": "2026-12-16T03:30Z", "competitors": sides, "status": status}
            return json.dumps({"events": [{"id": "401810000", "competitions": [competition]}]}).encode(), None
        if "/summary" not in url:
            return TestCachedRepliesAreNotChanged._espn_http(url, *args, **kwargs)
        teams = {"home": ("Los Angeles Lakers", "Los Angeles", "LAL"), "away": ("Denver Nuggets", "Denver", "DEN")}
        competitors = [
            {"homeAway": side, "team": {"displayName": name, "location": where, "abbreviation": abbr}}
            for side, (name, where, abbr) in teams.items()
        ]
        competition = {"date": "2026-12-23T03:30Z", "competitors": competitors, "status": {"type": {"state": "pre"}}}
        return json.dumps({"header": {"competitions": [competition]}}).encode(), None

    READERS = {
        "get_todays_markets": lambda mk: mk.get_todays_markets(sport="nba", date="2026-12-22", view="board"),
        "search_entity": lambda mk: mk.search_entity(sport="nba", query="Denver"),
        "get_game_lines": lambda mk: mk.get_game_lines(sport="nba", line="total"),
        "get_player_props": lambda mk: mk.get_player_props(sport="nba", stat="points"),
        "compare_odds": lambda mk: mk.compare_odds(sport="nba", event_id="401810001"),
        "compare_market_url": lambda mk: mk.compare_market_url(
            url="https://kalshi.com/markets/kxnbagame/x/kxnbagame-26dec22denlal"
        ),
        "get_sport_markets": lambda mk: mk.get_sport_markets(sport="nba", limit=20),
        "get_sport_markets (meta sport)": lambda mk: mk.get_sport_markets(sport="football", limit=20),
        "match_markets": lambda mk: mk.match_markets(sport="nba", date="2026-12-22"),
        "scan_ev": lambda mk: mk.scan_ev(sport="nba", date="2026-12-22"),
        "scan_ev (all sports)": lambda mk: mk.scan_ev(sport="all", date="2026-12-22"),
        "scan_arbitrage": lambda mk: mk.scan_arbitrage(sport="nba", date="2026-12-22"),
        "smart_money": lambda mk: mk.smart_money(sport="nba", date="2026-12-22"),
        "explain_price_move": lambda mk: mk.explain_price_move(sport="nba", query="Denver", date="2026-12-22"),
        "get_game_preview": lambda mk: mk.get_game_preview(sport="nba", query="Denver", date="2026-12-22"),
        "resolve_game_market": lambda mk: mk.resolve_game_market(sport="nba", event_id="401810001"),
        "get_live_tick": lambda mk: mk.get_live_tick(sport="nba", event_id="401810001"),
        "get_upsets": lambda mk: mk.get_upsets(sport="nba", date="2026-12-15"),
        "get_season_odds": lambda mk: mk.get_season_odds(sport="nba"),
    }

    #: Public markets commands that read no Kalshi listing, or say its gaps elsewhere, and why.
    NOT_LISTED = {
        "normalize_price": "converts a price; reads nothing",
        "evaluate_market": "evaluates the prices it is given; reads nothing",
        "get_market_price": "reads one market by its ticker, never a listing",
        "get_price_history": "reads one market's history by its ticker, never a listing",
    }

    def test_every_public_command_that_names_kalshi_is_checked(self):
        import inspect

        from sports_skills.markets import _connector as m

        commands = {
            name
            for name, fn in vars(m).items()
            if not name.startswith("_") and inspect.isfunction(fn) and fn.__module__ == m.__name__
        }
        reading = {name for name in commands if "kalshi" in inspect.getsource(getattr(m, name)).lower()}
        checked = {reader.split(" (")[0] for reader in self.READERS}
        assert reading - checked == set(self.NOT_LISTED)

    @pytest.fixture
    def cut(self, monkeypatch):
        from sports_skills import _espn_base, _replay, polymarket
        from sports_skills.kalshi import _connector as k
        from sports_skills.markets import _connector as m
        from sports_skills.polymarket import _connector as pm
        from sports_skills.prophetx import _connector as px

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(type(self), "LOOP", True)
        monkeypatch.setattr(k, "_http_fetch", self._kalshi_http)
        monkeypatch.setattr(_espn_base, "_http_fetch", self._espn_http)
        monkeypatch.setattr(_replay, "fetch", lambda *a, **kw: (None, {"error": True, "message": "offline"}))
        monkeypatch.setattr(pm, "_gamma_request", lambda *a, **kw: [])
        monkeypatch.setattr(px, "_backoff", lambda *a, **kw: None)
        monkeypatch.setattr(polymarket, "search_markets", lambda **kw: {"status": True, "data": {"markets": []}})
        real_loader = m._load_sport_module

        class Sport:  # the real module, with a game summary that names both teams
            def __init__(self, sport):
                self.real = real_loader(sport)

            def __getattr__(self, name):
                return getattr(self.real, name)

            get_game_summary = staticmethod(self._summary)

        monkeypatch.setattr(
            m, "_load_sport_module", lambda sport: Sport(sport) if sport == "nba" else real_loader(sport)
        )
        return m

    @pytest.mark.parametrize("reader", list(READERS))
    def test_the_gap_is_said_flagged_and_never_cached(self, reader, cut):
        from sports_skills import markets

        result = self.READERS[reader](markets)
        cuts = ((result.get("data") or {}).get("listing_gaps") or {}).get("cut", [])
        if reader == "scan_ev (all sports)":
            # Which sports' lists the one budget reaches first depends on thread order:
            # whichever were cut, each is said once.
            assert cuts, result
            assert all(result["message"].count(gap) == 1 for gap in cuts), result["message"]
        else:
            series = {
                "get_game_lines": "KXNBATOTAL",
                "get_player_props": "KXNBAPTS",
                "get_sport_markets (meta sport)": "KXEPLGAME",
                "get_season_odds": "KXNBA",
            }.get(reader, "KXNBAGAME")
            gap = f"{series} Kalshi repeated a page cursor"
            assert gap in cuts, result
            assert result["message"].count(gap) == 1, result["message"]
        assert cut._cacheable_odds(result) is False

    def test_a_scan_after_the_listing_recovers_is_read_again(self, cut, monkeypatch, tmp_path):
        from sports_skills import markets
        from sports_skills.kalshi import _connector as k

        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "on")
        monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
        assert "read only in part" in markets.scan_ev(sport="nba", date="2026-12-22")["message"]
        monkeypatch.setattr(type(self), "LOOP", False)
        monkeypatch.setattr(k, "_cache_get", lambda key, wait=False: None)  # Kalshi's own page cache, out of the way
        after = markets.scan_ev(sport="nba", date="2026-12-22")
        assert "read only in part" not in after["message"] and "listing_gaps" not in after["data"]

    def test_a_priced_game_is_not_listed_as_skipped(self, cut):
        from sports_skills import markets

        result = markets.scan_ev(sport="nba", date="2026-12-22")
        assert result["data"]["games_priced"] == 1
        assert not any("read a listing only in part" in row["reason"] for row in result["data"]["skipped"])


class TestTheBudgetCountsRequestsSent:
    """Games read in parallel each sent the same page; a 429 retry was a request no one counted."""

    def test_games_read_at_once_send_each_page_once(self, monkeypatch):
        import time

        from sports_skills import markets
        from sports_skills.kalshi import _connector as k

        _games, sent = TestASlateOfGamesReadsEachPageOnce._slate(monkeypatch, "cbb", 12, pages=5)
        fast = k._http_fetch

        def slow(url):
            time.sleep(0.03)  # every game asks before the first reply is cached
            return fast(url)

        monkeypatch.setattr(k, "_http_fetch", slow)
        result = markets.get_todays_markets(sport="cbb", date="2026-12-22", view="board")
        assert len(result["data"]["moneyline_board"]) == 12
        assert len(sent) == len(set(sent)) * 5

    def test_each_retry_after_a_429_counts(self, monkeypatch):
        import io
        import urllib.error

        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        sent = []

        def urlopen(request, *args, **kwargs):
            sent.append(request.full_url)
            if len(sent) % 3:
                raise urllib.error.HTTPError(request.full_url, 429, "slow down", {}, io.BytesIO(b""))
            return io.BytesIO(json.dumps({"events": [], "cursor": str(len(sent))}).encode())

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", k._live_http_fetch)
        monkeypatch.setattr(k.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(k._rate_limiter, "acquire", lambda: None)
        monkeypatch.setattr(k.time, "sleep", lambda seconds: None)
        result = kalshi.search_markets(sport="nba", query="AAA")
        assert len(sent) == k._SEARCH_PAGE_BUDGET
        assert f"budget of {k._SEARCH_PAGE_BUDGET} requests" in result["message"]

    def test_a_page_that_expires_while_read_is_looked_up_once(self, monkeypatch):
        from unittest.mock import patch

        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        sent = []

        def fetch(url):
            sent.append(url)
            return json.dumps({"events": [], "cursor": str(len(sent))}).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", fetch)
        first = {"series_ticker": "KXNBAGAME", "status": "open", "with_nested_markets": "true", "limit": 200}
        k._cache["kalshi:/events:" + json.dumps(first, sort_keys=True)] = ({"events": [], "cursor": "1"}, 60.0)
        with patch.object(k.time, "monotonic", side_effect=[59.999999] + [60.000001] * 500):
            kalshi.search_markets(sport="nba", query="AAA")
        assert len(sent) == k._SEARCH_PAGE_BUDGET


class TestOneReadOfAPageIsShared:
    """Callers that wanted a page another was reading waited for it, then each sent it
    again when it had failed: 12 waiters on a 503 sent 12 requests one after another."""

    PAGE = {"series_ticker": "KXNBAGAME", "status": "open", "with_nested_markets": "true", "limit": 200}

    @pytest.fixture
    def wire(self, monkeypatch):
        """The real transport, with ``urlopen`` answering from ``wire.reply(n)`` (n = 1, 2, ...)."""
        import io
        import time
        import urllib.error

        from sports_skills.kalshi import _connector as k

        pause = time.sleep

        class Wire:
            sent = []
            delay = 0.2
            lock = threading.Lock()

            @staticmethod
            def reply(n):
                return {"events": [], "cursor": ""}

            @classmethod
            def urlopen(cls, request, *args, **kwargs):
                with cls.lock:
                    cls.sent.append(request.full_url)
                    n = len(cls.sent)
                pause(cls.delay)
                reply = cls.reply(n)
                if isinstance(reply, int):
                    raise urllib.error.HTTPError(request.full_url, reply, "err", {}, io.BytesIO(b""))
                if isinstance(reply, Exception):
                    raise reply
                return io.BytesIO(json.dumps(reply).encode())

        Wire.sent = []
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", k._live_http_fetch)
        monkeypatch.setattr(k._rate_limiter, "acquire", lambda: None)
        monkeypatch.setattr(k.time, "sleep", lambda seconds: None)  # the 429 pauses
        monkeypatch.setattr(k.urllib.request, "urlopen", Wire.urlopen)
        yield Wire
        assert k._flights == {}  # no record outlives its read

    @staticmethod
    def _at_once(n, fn):
        import time
        from concurrent.futures import ThreadPoolExecutor

        start = threading.Barrier(n)

        def run(i):
            start.wait()
            return fn(i)

        began = time.monotonic()
        with ThreadPoolExecutor(n) as pool:
            out = list(pool.map(run, range(n)))
        return out, time.monotonic() - began

    @staticmethod
    def _search(i):
        from sports_skills.kalshi import _connector as k

        with k.one_page_budget():
            budget = k._page_budget()
            result = k.search_markets({"params": {"series_ticker": "KXNBAGAME", "query": "Denver"}})
            return result, k._SEARCH_PAGE_BUDGET - budget.pages

    def test_a_success_is_sent_once_and_shared_free(self, wire):
        out, elapsed = self._at_once(12, self._search)
        assert len(wire.sent) == 1 and elapsed < 1.2
        assert all(result["status"] for result, _ in out)
        assert sorted(spent for _, spent in out) == [0] * 11 + [1]

    @pytest.mark.parametrize("failure", [503, TimeoutError("timed out")], ids=["503", "timeout"])
    def test_a_failure_is_sent_once_and_shared(self, wire, failure):
        wire.reply = staticmethod(lambda n: failure)
        out, elapsed = self._at_once(12, self._search)
        assert len(wire.sent) == 1
        assert elapsed < 1.2  # one request (0.2 s), not 12 in a row (2.4 s)
        assert [result["status"] for result, _ in out] == [False] * 12
        assert len({result["message"] for result, _ in out}) == 1
        assert sorted(spent for _, spent in out) == [0] * 11 + [1]

    def test_a_page_that_recovers_is_sent_again_by_later_callers(self, wire):
        wire.reply = staticmethod(lambda n: 503 if n == 1 else {"events": [], "cursor": ""})
        first, _ = self._at_once(6, self._search)
        later, _ = self._at_once(6, self._search)
        assert len(wire.sent) == 2
        assert [r["status"] for r, _ in first] == [False] * 6 and [r["status"] for r, _ in later] == [True] * 6

    def test_a_reader_out_of_budget_hands_the_page_to_a_funded_waiter(self, wire):
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        # The first reader can pay one send: Kalshi answers 429 and it cannot pay the retry.
        wire.reply = staticmethod(lambda n: 429 if n == 1 else {"events": [], "cursor": ""})
        poor, funded = k._PageBudget(1), [k._PageBudget(5) for _ in range(11)]
        with ThreadPoolExecutor(12) as pool:
            leader = pool.submit(k._request_page, "/events", self.PAGE, 60, poor)
            while not wire.sent:
                pass
            waiters = [pool.submit(k._request_page, "/events", self.PAGE, 60, b) for b in funded]
            replies = [w.result(timeout=10) for w in waiters]
        assert leader.result()["status_code"] == 429
        assert replies == [{"events": [], "cursor": ""}] * 11
        assert len(wire.sent) == 2  # the 429, then one read by a waiter for all of them
        assert sorted(b.pages for b in funded) == [4] + [5] * 10

    def test_a_waiter_waits_no_longer_than_a_read_may_take(self, wire, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        monkeypatch.setattr(k, "_FLIGHT_WAIT", 0.05)
        with ThreadPoolExecutor(2) as pool:
            leader = pool.submit(k._request_page, "/events", self.PAGE, 60, k._PageBudget(5))
            while not wire.sent:
                pass
            waiter = k._request_page("/events", self.PAGE, 60, k._PageBudget(5))
            assert "no reply within" in waiter["message"] and waiter["error"]
            assert leader.result() == {"events": [], "cursor": ""}
        assert len(wire.sent) == 1

    def test_an_exception_reaches_every_waiter_and_leaves_no_record(self, wire, monkeypatch):
        from sports_skills.kalshi import _connector as k

        def broken(url):
            wire.sent.append(url)
            threading.Event().wait(0.2)
            raise RuntimeError("fixture")

        monkeypatch.setattr(k, "_http_fetch", broken)
        out, _ = self._at_once(6, self._search)
        assert len(wire.sent) == 1
        assert all(not r["status"] and "fixture" in r["message"] for r, _ in out)

    def test_a_read_of_the_page_from_inside_its_own_read_does_not_wait_on_itself(self, wire, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        real, inside = k._http_fetch, []

        def nested(url):
            if not inside:
                inside.append(url)
                k._request_page("/events", self.PAGE, 60, None)  # the same page, on this thread
            return real(url)

        monkeypatch.setattr(k, "_http_fetch", nested)
        with ThreadPoolExecutor(1) as pool:
            reply = pool.submit(k._request_page, "/events", self.PAGE, 60, None).result(timeout=5)
        assert reply == {"events": [], "cursor": ""} and len(wire.sent) == 2

    def test_a_429_storm_on_one_list_of_a_board_is_one_retry_chain(self, wire, monkeypatch):
        import urllib.parse
        from collections import Counter

        from sports_skills import markets

        TestASlateOfGamesReadsEachPageOnce._slate(monkeypatch, "nba", 12)
        from sports_skills.kalshi import _connector as k

        monkeypatch.setattr(k, "_http_fetch", k._live_http_fetch)
        wire.delay = 0.01

        def reply_for(url):
            return 429 if "series_ticker=KXNBAGAME" in url else {"events": [], "cursor": ""}

        opened = wire.urlopen

        def urlopen(request, *args, **kwargs):
            wire.reply = staticmethod(lambda n: reply_for(request.full_url))
            return opened(request)

        monkeypatch.setattr(k.urllib.request, "urlopen", urlopen)
        result = markets.get_todays_markets(sport="nba", date="2026-12-22", view="board")
        sent = Counter(urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)["series_ticker"][0] for u in wire.sent)
        # One request and its two retries for the failing list; the board needs no other list.
        assert sent == {"KXNBAGAME": 3}
        assert "KXNBAGAME failed: HTTP 429" in result["message"]
        assert result["message"].count("HTTP 429 from") == 1  # the failure is said once

    @staticmethod
    def _seen_waiting(monkeypatch):
        """A semaphore released each time a caller starts waiting on another's read."""
        from sports_skills.kalshi import _connector as k

        waiting = threading.Semaphore(0)

        class Done(threading.Event):
            def wait(self, timeout=None):
                waiting.release()
                return super().wait(timeout)

        made = k._Flight.__init__

        def init(self):
            made(self)
            self.done = Done()

        monkeypatch.setattr(k._Flight, "__init__", init)
        return waiting

    def test_the_wait_is_one_request_and_its_retries(self):
        from sports_skills.kalshi import _connector as k

        # 30 s per attempt, three attempts, and the 1 s and 2 s pauses between them.
        assert (k._TRANSPORT_TIMEOUT, k._RETRY_WAITS, k._FLIGHT_WAIT) == (30, (1, 2), 93)

    def test_an_older_failure_seen_late_does_not_undo_a_newer_success(self, wire, monkeypatch):
        """Same call (one budget), two reads of a page: the first failed, the second worked.
        A caller of that call who saw the first outcome late must not record it over the
        second: the call's next read of the page would get the old 503."""
        from sports_skills.kalshi import _connector as k

        waiting = self._seen_waiting(monkeypatch)
        in_wire, answer, paused, resume = (threading.Event() for _ in range(4))
        wire.delay = 0
        success = {"events": [{"event_ticker": "KXNBAGAME-1"}], "cursor": ""}

        def reply(n):
            if n == 1:
                in_wire.set()
                assert answer.wait(5)
                return 503
            return success

        wire.reply = staticmethod(reply)
        made = k._Flight.__init__

        def init(self):  # the late caller pauses once the first read's outcome is in
            made(self)
            done = self.done.wait

            def wait(timeout=None):
                over = done(timeout)
                if threading.current_thread().name == "late":
                    paused.set()
                    assert resume.wait(5)
                return over

            self.done.wait = wait

        monkeypatch.setattr(k._Flight, "__init__", init)
        call = k._PageBudget(10)
        out = {}

        def read(name, budget):
            out[name] = k._request_page("/events", self.PAGE, 60, budget)

        first = threading.Thread(target=read, args=("first", k._PageBudget(10)))
        late = threading.Thread(target=read, args=("late", call), name="late")
        first.start()
        assert in_wire.wait(5)
        late.start()
        assert waiting.acquire(timeout=5)  # the late caller waits on the first read
        answer.set()
        assert paused.wait(5)  # it has the 503, not yet recorded
        assert k._request_page("/events", self.PAGE, 60, call) == success  # the second read
        resume.set()
        first.join(5)
        late.join(5)
        assert out["first"]["status_code"] == 503 and out["late"]["status_code"] == 503
        assert len(wire.sent) == 2 and call.failed == {}
        k._cache.clear()
        assert k._request_page("/events", self.PAGE, 60, call) == success  # not the old 503
        assert len(wire.sent) == 3

    def test_a_failure_is_kept_for_the_call_until_the_page_is_read(self, wire, monkeypatch):
        """A call's failed page is not sent again by that call; once another call has read
        it (the cache is warm) the failure is dropped, and it does not come back."""
        from sports_skills.kalshi import _connector as k

        wire.delay = 0
        success = {"events": [{"event_ticker": "KXNBAGAME-1"}], "cursor": ""}
        wire.reply = staticmethod(lambda n: 503 if n == 1 else success)
        call = k._PageBudget(10)
        assert k._request_page("/events", self.PAGE, 60, call)["status_code"] == 503
        assert k._request_page("/events", self.PAGE, 60, call)["status_code"] == 503
        assert len(wire.sent) == 1 and call.pages == 9  # the second read is the call's failure
        assert k._request_page("/events", self.PAGE, 60, k._PageBudget(10)) == success  # another call
        assert k._request_page("/events", self.PAGE, 60, call) == success  # from the cache
        assert len(wire.sent) == 2 and call.pages == 9 and call.failed == {}
        k._cache.clear()
        assert k._request_page("/events", self.PAGE, 60, call) == success
        assert len(wire.sent) == 3

    def test_a_failure_shared_with_a_waiter_is_kept_for_the_waiters_call(self, wire, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        waiting = self._seen_waiting(monkeypatch)
        in_wire, answer = threading.Event(), threading.Event()
        wire.delay = 0

        def reply(n):
            if n == 1:
                in_wire.set()
                assert answer.wait(5)
                return 503
            return {"events": [], "cursor": ""}

        wire.reply = staticmethod(reply)
        call = k._PageBudget(10)
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(k._request_page, "/events", self.PAGE, 60, k._PageBudget(10))
            assert in_wire.wait(5)
            waiter = pool.submit(k._request_page, "/events", self.PAGE, 60, call)
            assert waiting.acquire(timeout=5)
            answer.set()
            assert first.result(5)["status_code"] == waiter.result(5)["status_code"] == 503
        assert k._request_page("/events", self.PAGE, 60, call)["status_code"] == 503  # not sent again
        assert len(wire.sent) == 1 and call.pages == 10

    def test_the_readers_caller_changing_its_reply_does_not_change_the_waiters(self, wire, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        waiting = self._seen_waiting(monkeypatch)
        in_wire, answer, changed = threading.Event(), threading.Event(), threading.Event()
        wire.delay = 0
        success = {"events": [{"event_ticker": "KXNBAGAME-1"}], "cursor": ""}

        def reply(n):
            in_wire.set()
            assert answer.wait(5)
            return success

        wire.reply = staticmethod(reply)
        made = k._Flight.__init__

        def init(self):  # the waiter takes its copy only once the reader's caller changed its reply
            made(self)
            done = self.done.wait

            def wait(timeout=None):
                over = done(timeout)
                if threading.current_thread().name.startswith("waiter"):
                    assert changed.wait(5)
                return over

            self.done.wait = wait

        monkeypatch.setattr(k._Flight, "__init__", init)

        def lead():
            mine = k._request_page("/events", self.PAGE, 60, k._PageBudget(10))
            mine["events"][0]["event_ticker"] = "changed"
            changed.set()
            return mine

        with ThreadPoolExecutor(1) as pool:
            leader = pool.submit(lead)
            assert in_wire.wait(5)
            with ThreadPoolExecutor(1, thread_name_prefix="waiter") as others:
                waiter = others.submit(k._request_page, "/events", self.PAGE, 60, k._PageBudget(10))
                assert waiting.acquire(timeout=5)
                answer.set()
                assert waiter.result(5) == success
            assert leader.result(5)["events"][0]["event_ticker"] == "changed"
        assert len(wire.sent) == 1

    def test_a_reader_of_the_call_that_failed_the_page_meanwhile_is_not_sent_again(self, wire, monkeypatch):
        """The call's failure was looked up, then the read registered, in two steps: another
        reader of the call failed the page in between, and this one sent it again."""
        from sports_skills.kalshi import _connector as k

        wire.delay = 0
        wire.reply = staticmethod(lambda n: 503 if n == 1 else {"events": [], "cursor": ""})
        paused, go = threading.Event(), threading.Event()
        real = k._flights_guard

        class Guard:  # the first reader stops right after its first step under the lock
            def __enter__(self):
                real.acquire()

            def __exit__(self, *exc):
                real.release()
                if threading.current_thread().name == "first" and not paused.is_set():
                    paused.set()
                    assert go.wait(5)

        monkeypatch.setattr(k, "_flights_guard", Guard())
        made = k._Flight.__init__

        def init(self):  # the second reader waiting on the first one's read lets it go on
            made(self)
            done = self.done.wait

            def wait(timeout=None):
                go.set()
                return done(timeout)

            self.done.wait = wait

        monkeypatch.setattr(k._Flight, "__init__", init)
        call, out = k._PageBudget(10), {}

        def read(name):
            out[name] = k._request_page("/events", self.PAGE, 60, call)
            go.set()

        first = threading.Thread(target=read, args=("first",), name="first")
        first.start()
        assert paused.wait(5)
        second = threading.Thread(target=read, args=("second",))
        second.start()
        second.join(5)
        first.join(5)
        assert out["first"]["status_code"] == out["second"]["status_code"] == 503
        assert len(wire.sent) == 1 and call.pages == 9  # one outcome, one send

    @pytest.mark.parametrize(("message", "said"), [(None, "Unknown error"), (3, "3"), ("", "Unknown error")])
    def test_an_error_reply_whose_message_is_not_text_fails_the_page_for_everyone(
        self, wire, monkeypatch, message, said
    ):
        """A 200 {"error": true, "message": null} raised inside the reader's bookkeeping:
        the reader's caller got an AttributeError and every waiter waited the full 93 s."""
        import time
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        wire.reply = staticmethod(lambda n: {"error": True, "message": message})
        monkeypatch.setattr(k, "_FLIGHT_WAIT", 5)
        began = time.monotonic()
        out, _ = self._at_once(6, self._search)
        assert time.monotonic() - began < 2 and len(wire.sent) == 1
        assert [result["status"] for result, _ in out] == [False] * 6
        assert all(result["message"] == f"API error (unknown): {said}" for result, _ in out), out
        with ThreadPoolExecutor(1) as pool:  # nothing raises out of the reader either
            assert k._check_error(pool.submit(k._request_page, "/events", self.PAGE, 60, None).result(5))

    def test_waiters_are_never_stranded_by_the_readers_bookkeeping(self, wire, monkeypatch):
        import time

        from sports_skills.kalshi import _connector as k

        def broken(budget, key, flight):
            raise RuntimeError("bookkeeping")

        monkeypatch.setattr(k, "_settle", broken)
        monkeypatch.setattr(k, "_FLIGHT_WAIT", 5)
        began = time.monotonic()
        out, _ = self._at_once(6, self._search)
        assert time.monotonic() - began < 2 and len(wire.sent) == 1
        # The reader's caller has its reply; each waiter the failure, said, not raised.
        assert sorted(result["status"] for result, _ in out) == [False] * 5 + [True]
        assert all("Kalshi page not read: bookkeeping" in r["message"] for r, _ in out if not r["status"]), out
        assert k._flights == {}

    def test_each_waiter_gets_its_own_copy_of_the_reply(self, wire, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        waiting = self._seen_waiting(monkeypatch)
        in_wire, answer = threading.Event(), threading.Event()
        wire.delay = 0
        success = {"events": [{"event_ticker": "KXNBAGAME-1"}], "cursor": ""}

        def reply(n):
            in_wire.set()
            assert answer.wait(5)
            return success

        wire.reply = staticmethod(reply)

        def read():
            return k._request_page("/events", self.PAGE, 60, k._PageBudget(10))

        with ThreadPoolExecutor(3) as pool:
            leader = pool.submit(read)
            assert in_wire.wait(5)
            waiters = [pool.submit(read) for _ in range(2)]
            assert waiters and all(waiting.acquire(timeout=5) for _ in waiters)
            answer.set()
            replies = [leader.result(5)] + [w.result(5) for w in waiters]
        replies[1]["events"][0]["event_ticker"] = "changed"
        replies[1]["events"].append({})
        assert len(wire.sent) == 1
        assert replies[0] == replies[2] == success
        assert k._request_page("/events", self.PAGE, 60, None) == success  # the cached page too

    def test_the_wait_stays_bounded_across_hand_overs(self, wire, monkeypatch):
        """The reader runs out of its budget after a 429 and a waiter takes the page over:
        the others' wait still ends one wait after they started, not one per reader."""
        from concurrent.futures import ThreadPoolExecutor

        from sports_skills.kalshi import _connector as k

        waiting = self._seen_waiting(monkeypatch)
        monkeypatch.setattr(k, "_FLIGHT_WAIT", 0.4)
        wire.delay = 0.25  # each send: the second ends 0.5 s in, past the 0.4 s wait
        wire.reply = staticmethod(lambda n: 429 if n == 1 else {"events": [], "cursor": ""})

        def read(pages):
            return k._request_page("/events", self.PAGE, 60, k._PageBudget(pages))

        with ThreadPoolExecutor(6) as pool:
            first = pool.submit(read, 1)  # no request left for the retry
            while not wire.sent:
                threading.Event().wait(0.001)
            waiters = [pool.submit(read, 10) for _ in range(5)]
            assert all(waiting.acquire(timeout=5) for _ in waiters)
            assert first.result(5).get("unsent_retry")
            replies = [w.result(5) for w in waiters]
        assert len(wire.sent) == 2
        timed_out = [r for r in replies if r.get("message") == "no reply within 0.4 seconds"]
        assert len(timed_out) == 4 and replies.count({"events": [], "cursor": ""}) == 1


class TestAGapIsCarriedAsData:
    """A gap was found again by reading messages: a team named Hawai'i lost it, two games said it twice."""

    def _board(self, monkeypatch, names, http=None, sport="cbb"):
        from sports_skills import markets
        from sports_skills.kalshi import _connector as k
        from sports_skills.markets import _connector as m

        games = []
        for code in [sport] if isinstance(sport, str) else sport:
            for i, name in enumerate(names):
                game = _scheduled_game(code, f"AA{i}", name, f"BB{i}", f"Home {i}", "2026-12-22T19:00Z")
                game["event_id"] = str(len(games) + 1)
                games.append(game)
        sport = sport if isinstance(sport, str) else "all"
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", http or (lambda url: (b'{"events": [], "cursor": "1"}', None)))
        monkeypatch.setattr(m, "_fetch_all_schedules", lambda *a, **kw: (games, []))
        monkeypatch.setattr(m, "_find_poly_game_market", lambda *a, **kw: (None, "", False))
        monkeypatch.setattr(m, "_attach_other_venues", lambda *a: None)
        return markets.get_todays_markets(sport=sport, date="2026-12-22", view="board")

    @pytest.mark.parametrize("names", [["Hawai'i"], ["Hawai'i", "Hawai'i Rainbow Warriors"], ["Away 0", "Away 1"]])
    def test_each_gap_is_said_once_whatever_the_names(self, names, monkeypatch):
        result = self._board(monkeypatch, names)
        gap = "KXNCAAMBGAME Kalshi repeated a page cursor"
        assert result["message"].count(gap) == 1, result["message"]
        assert gap in result["data"]["listing_gaps"]["cut"]

    def test_a_failed_list_and_a_cut_one_are_both_said(self, monkeypatch):
        def http(url):
            if "series_ticker=KXNBAGAME" in url:
                return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
            return b'{"events": [], "cursor": "1"}', None

        result = self._board(monkeypatch, ["Away 0"], http, ("nba", "nhl"))
        gaps = result["data"]["listing_gaps"]
        assert gaps == {"failed": ["KXNBAGAME failed: HTTP 503"], "cut": ["KXNHLGAME Kalshi repeated a page cursor"]}
        assert result["message"].count("KXNBAGAME failed: HTTP 503") == 1
        assert result["message"].count("KXNHLGAME Kalshi repeated a page cursor") == 1

    def test_search_names_a_failed_list_and_a_cut_one(self, monkeypatch):
        from sports_skills import kalshi
        from sports_skills.kalshi import _connector as k

        def http(url):
            if "series_ticker=KXNBA&" in url:
                return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
            return b'{"events": [], "cursor": "1"}', None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", http)
        result = kalshi.search_markets(sport="nba", query="AAA")
        assert "KXNBA failed: HTTP 503" in result["message"]
        assert "KXNBAGAME Kalshi repeated a page cursor" in result["message"]
        assert result["data"]["failed_reasons"] == ["KXNBA failed: HTTP 503"]
        assert "KXNBAGAME" in result["data"]["truncated_series"]


def _one_event_per_list(url):
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    series = query.get("series_ticker", [""])[0]
    events = [
        {
            "event_ticker": f"{series}-26DEC22E{i}",
            "title": f"{series} event {i}",
            "markets": [{"ticker": f"{series}-26DEC22E{i}-YES", "title": "Winner?", "status": "active"}],
        }
        for i in range(2)
    ]
    return json.dumps({"events": events, "cursor": ""}).encode(), None


@pytest.mark.parametrize("sport", sorted(__import__("sports_skills.kalshi._connector").kalshi._connector.KALSHI_SERIES))
def test_a_complete_read_keeps_the_sports_own_order(sport, monkeypatch):
    """Game lists are read first, but the answer keeps the order KALSHI_SERIES gives, as before."""
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", _one_event_per_list)
    listed = k.KALSHI_SERIES[sport]
    expected = [f"{series}-26DEC22E{i}" for series in listed for i in range(2)]
    events = kalshi.get_todays_events(sport=sport, limit=200)["data"]["events"]
    assert [event["event_ticker"] for event in events] == expected
    markets = kalshi.search_markets(sport=sport, limit=1000)["data"]["markets"]
    assert [market["event_ticker"] for market in markets] == expected
    first = kalshi.search_markets(sport=sport, query="event", limit=1)["data"]["markets"]
    assert [market["event_ticker"] for market in first] == expected[:1]


def test_a_world_cup_slate_of_fifty_matches_still_lists_the_winner_first(monkeypatch):
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    def http(url):
        series = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("series_ticker", [""])[0]
        count = {"KXMENWORLDCUP": 1, "KXWCGAME": 50}.get(series, 0)
        events = [
            {"event_ticker": f"{series}-26JUN{i:02d}", "title": "x", "markets": [{"ticker": f"{series}-{i}-A"}]}
            for i in range(count)
        ]
        return json.dumps({"events": events, "cursor": ""}).encode(), None

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", http)
    events = kalshi.get_todays_events(sport="worldcup", limit=50)["data"]["events"]
    assert events[0]["event_ticker"] == "KXMENWORLDCUP-26JUN00" and len(events) == 50


def test_events_and_markets_with_no_ticker_are_never_merged():
    from sports_skills.kalshi._connector import _add_event

    events, index = [], {}
    for name in ("a", "b"):
        _add_event(events, index, {"event_ticker": "", "title": name, "markets": []})
    _add_event(events, index, {"event_ticker": "E", "markets": [{"ticker": None, "title": "x"}, {"ticker": "T"}]})
    _add_event(events, index, {"event_ticker": "E", "markets": [{"ticker": None, "title": "y"}, {"ticker": "T"}]})
    assert [event["title"] for event in events[:2]] == ["a", "b"]
    assert [market.get("title") for market in events[2]["markets"]] == ["x", None, "y"]


def test_a_read_of_no_markets_sends_no_request(monkeypatch):
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    sent = []
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", lambda url: sent.append(url) or (b'{"markets": []}', None))
    kalshi.get_esports_odds(game="cs2", limit=0)
    assert sent == []


@pytest.mark.parametrize("limit", [0, -1])
@pytest.mark.parametrize(
    ("command", "kwargs", "message"),
    [
        ("get_events", {}, "Retrieved 0 events"),
        ("get_markets", {}, "Retrieved 0 markets"),
        ("get_trades", {}, "Retrieved 0 trades"),
        ("get_todays_events", {"sport": "nba"}, "Retrieved 0 NBA events"),
        ("search_markets", {"sport": "nba", "query": "Denver"}, "Found 0 markets"),
        ("get_esports_odds", {}, "Retrieved 0 esports markets"),
    ],
)
def test_every_command_asked_for_no_rows_sends_nothing(command, kwargs, message, limit, monkeypatch):
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    sent = []
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", lambda url: sent.append(url) or (b'{"events": [], "markets": []}', None))
    result = getattr(kalshi, command)(limit=limit, **kwargs)
    assert sent == [] and result["status"] is True and result["message"] == message
    assert result["data"]["count" if command != "get_esports_odds" else "markets"] in (0, [])


_NO_LIST = "no events list"


@pytest.mark.parametrize(
    ("reply", "why"),
    [
        ({"cursor": ""}, _NO_LIST),
        ({"events": None}, _NO_LIST),
        ({"events": {}}, _NO_LIST),
        ([], _NO_LIST),
        ("events", _NO_LIST),
        (None, "empty reply (null)"),  # a reply of null, never "out of budget"
        ({"events": [None]}, "an entry that is not an event"),
        ({"events": [{"event_ticker": "KXNBAGAME-X"}, "x"]}, "an entry that is not an event"),
        ({"events": [], "cursor": ["3"]}, "cursor is not text"),
        ({"events": [], "cursor": 3}, "cursor is not text"),
    ],
)
def test_a_page_with_no_events_list_is_a_failed_page(reply, why, monkeypatch):
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    def http(url):
        if "KXNBAGAME" not in url:
            return b'{"events": [], "cursor": ""}', None
        if "cursor=" in url:
            return json.dumps(reply).encode(), None
        return json.dumps({"events": [], "cursor": "2"}).encode(), None

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", http)
    events, err = k._fetch_events_paged({"series_ticker": "KXNBAGAME"}, None)
    assert events == [] and why in err["message"]
    result = kalshi.search_markets(sport="nba", query="AAA")
    assert any(r.startswith("KXNBAGAME") and why in r for r in result["data"]["failed_reasons"]), result


class TestRowsThatShareATitle:
    """Every row of an award reads "Who will win Hart Memorial Trophy?": each names whom it is for."""

    @staticmethod
    def _search(monkeypatch, rows, **params):
        event = {"event_ticker": "KXNHLHART-27", "series_ticker": "KXNHLHART", "title": "NHL Hart Memorial Trophy"}
        event["markets"] = [
            {
                "ticker": f"KXNHLHART-27-{i}",
                "title": title,
                "yes_sub_title": runner,
                "status": "active",
                "yes_bid_dollars": "0.10",
            }
            for i, (title, runner) in enumerate(rows)
        ]
        page = json.dumps({"events": [event], "cursor": ""}).encode()
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", lambda url: (page, None))
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        return k.search_markets({"params": {"series_ticker": "KXNHLHART", **params}})

    HART = [
        ("Who will win Hart Memorial Trophy?", "Connor McDavid"),
        ("Who will win Hart Memorial Trophy?", "Nathan MacKinnon"),
    ]

    def test_a_shared_title_names_the_runner(self, monkeypatch):
        result = self._search(monkeypatch, self.HART)
        assert [m["title"] for m in result["data"]["markets"]] == [
            "Who will win Hart Memorial Trophy: Connor McDavid",
            "Who will win Hart Memorial Trophy: Nathan MacKinnon",
        ]

    def test_a_query_finds_the_runner_a_shared_title_names(self, monkeypatch):
        result = self._search(monkeypatch, self.HART, query="MacKinnon")
        assert [m["ticker"] for m in result["data"]["markets"]] == ["KXNHLHART-27-1"]

    def test_a_title_of_its_own_is_left_alone(self, monkeypatch):
        rows = [("Will Connor McDavid win?", "Connor McDavid"), ("Will Nathan MacKinnon win?", "Nathan MacKinnon")]
        result = self._search(monkeypatch, rows)
        assert [m["title"] for m in result["data"]["markets"]] == [title for title, _ in rows]

    def test_rows_without_a_title_read_as_before(self, monkeypatch):
        result = self._search(monkeypatch, [(None, "Connor McDavid"), (None, "Nathan MacKinnon")])
        assert result["status"] is True
        assert [m["title"] for m in result["data"]["markets"]] == [None, None]


class TestARunnerQueryReadsOneFieldAtATime:
    """A row matches when every query word is in one of its title, subtitle or runner."""

    @staticmethod
    def _tickers(monkeypatch, event, query, series):
        page = json.dumps({"events": [event], "cursor": ""}).encode()
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", lambda url: (page, None))
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        result = k.search_markets({"params": {"series_ticker": series, "query": query}})
        return [m["ticker"] for m in result["data"]["markets"]]

    @staticmethod
    def _award(*rows):
        return {
            "event_ticker": "KXNBAMVP-27",
            "series_ticker": "KXNBAMVP",
            "title": "Pro Basketball MVP",
            "markets": [
                {"ticker": f"KXNBAMVP-27-{i}", "title": title, "yes_sub_title": runner, "status": "active"}
                for i, (title, runner) in enumerate(rows)
            ],
        }

    @pytest.mark.parametrize(
        "rows",
        [
            [("Who wins?", "Victor Jones")],
            [("Winner A?", "Victor Jones"), ("Winner B?", "Luka Smith")],
            [(None, "Victor Jones"), (None, "Luka Smith")],
        ],
        ids=["singleton", "distinct", "null"],
    )
    def test_the_runner_is_found_whatever_the_title(self, monkeypatch, rows):
        assert self._tickers(monkeypatch, self._award(*rows), "Victor", "KXNBAMVP") == ["KXNBAMVP-27-0"]

    def test_words_from_two_fields_do_not_make_a_match(self, monkeypatch):
        event = self._award(("Who wins in Dallas?", "Victor Jones"), ("Who wins in Dallas?", "Luka Smith"))
        assert self._tickers(monkeypatch, event, "Dallas Victor", "KXNBAMVP") == []

    GAME = {
        "event_ticker": "KXNBAGAME-26DEC22LALDAL",
        "series_ticker": "KXNBAGAME",
        "title": "Los Angeles L at Dallas",
        "markets": [
            {
                "ticker": f"KXNBAGAME-26DEC22LALDAL-{code}",
                "title": "Los Angeles L at Dallas Winner?",
                "yes_sub_title": team,
                "status": "active",
            }
            for code, team in (("LAL", "Los Angeles L"), ("DAL", "Dallas"))
        ],
    }

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("Lakers", ["LAL", "DAL"]),
            ("Dallas", ["LAL", "DAL"]),
            ("Mavericks", ["LAL", "DAL"]),
            ("Los Angeles Dallas", ["LAL", "DAL"]),
            ("Dallas Victor", []),
            ("Celtics", []),
            ("winner", ["LAL", "DAL"]),
        ],
    )
    def test_ordinary_game_queries_are_unchanged(self, monkeypatch, query, expected):
        tickers = self._tickers(monkeypatch, self.GAME, query, "KXNBAGAME")
        assert tickers == [f"KXNBAGAME-26DEC22LALDAL-{code}" for code in expected]


@pytest.mark.parametrize(
    "reply, why",
    [
        ({"markets": None}, "no markets list"),
        ({"cursor": ""}, "no markets list"),
        ({"markets": ["not-a-dict"]}, "an entry that is not a market"),
        ({"markets": [], "cursor": 123}, "cursor is not text"),
    ],
)
def test_an_esports_page_with_no_markets_list_is_a_failed_page(reply, why, monkeypatch):
    """One bad /markets page aborted every game ("'NoneType' object is not iterable"),
    or sent a number as the cursor and called it a repeated cursor."""
    from sports_skills import kalshi
    from sports_skills.kalshi import _connector as k

    market = {"ticker": "LOL1", "title": "A vs B", "last_price_dollars": "0.51", "status": "open"}
    sent = []

    def http(url):
        sent.append(url)
        if "KXCS2GAME" in url:
            return json.dumps(reply).encode(), None
        return json.dumps({"markets": [market], "cursor": ""}).encode(), None

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(k, "_cache", {})
    monkeypatch.setattr(k, "_http_fetch", http)
    result = kalshi.get_esports_odds()
    assert result["status"] is True, result
    assert result["data"]["failed_series"] == ["KXCS2GAME"]
    assert any(r.startswith("KXCS2GAME") and why in r for r in result["data"]["failed_reasons"]), result
    assert "repeated a page cursor" not in result["message"]
    assert [m["ticker"] for m in result["data"]["markets"]] == ["LOL1", "LOL1"]
    assert sum("KXCS2GAME" in u for u in sent) == 1  # the bad page is not sent again with its cursor
