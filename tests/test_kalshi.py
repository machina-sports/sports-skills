"""Unit tests for the kalshi module (no network)."""

import json
import urllib.error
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
                    "title": title if i == match_at else "Other vs Other",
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
            "No match in the events read; the search is incomplete: KXNCAAMBGAME stopped after 25 pages (5000 events)"
        )

    def test_a_match_inside_the_bound_is_returned_with_the_gap_said(self, monkeypatch):
        from sports_skills.kalshi._connector import search_markets

        self._listing(monkeypatch, length=0, match_at=3, endless=True)
        result = search_markets({"params": {"query": "Furman"}})
        assert result["status"] is True
        assert result["message"] == (
            "Found 1 markets; the search is incomplete: the events feed stopped after 25 pages (5000 events)"
        )
        assert result["data"]["truncated_series"] == ["the events feed stopped after 25 pages (5000 events)"]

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
