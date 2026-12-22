"""Unit tests for the kalshi module (no network)."""

import json
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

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
        assert m["yes_bid"] == 16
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
