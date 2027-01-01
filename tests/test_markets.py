"""Tests for markets orchestration module."""

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import pytest

from sports_skills.markets._connector import (
    KALSHI_SERIES,
    MATCH_THRESHOLD,
    META_SPORT_ALIASES,
    META_SPORTS,
    POLYMARKET_SPORTS,
    SCOREBOARD_SPORTS,
    _best_matches,
    _extract_games,
    _kalshi_ticker_identity,
    _match_score,
    _normalize_name,
    _normalize_price,
    _parse_kalshi_event_tail,
    _polymarket_arb_outcomes,
    _search_prophetx,
    _success_partial,
    compare_odds,
    evaluate_market,
    get_live_tick,
    get_mock_tick,
    get_plays_near_timestamp,
    get_sport_markets,
    get_sport_schedule,
    get_todays_markets,
    normalize_price,
    resolve_game_market,
    search_entity,
)


@pytest.fixture(autouse=True)
def _no_novig():
    """Keep the Novig and Gemini venues offline; these tests pin the other venues."""
    with (
        patch("sports_skills.markets._connector._search_novig", return_value=[]),
        patch("sports_skills.markets._connector._search_gemini", return_value=[]),
    ):
        yield


# ============================================================
# Name Normalization
# ============================================================


class TestNormalizeName:
    def test_lowercase(self):
        assert _normalize_name("Kansas City Chiefs") == "kansas city chiefs"

    def test_strip_punctuation(self):
        assert _normalize_name("L.A. Lakers") == "la lakers"

    def test_collapse_whitespace(self):
        assert _normalize_name("  New   York   Knicks  ") == "new york knicks"

    def test_empty(self):
        assert _normalize_name("") == ""

    def test_mixed(self):
        assert _normalize_name("St. Louis Blues!") == "st louis blues"


# ============================================================
# Match Score
# ============================================================


class TestMatchScore:
    def test_exact_match(self):
        assert _match_score("Lakers", "Lakers") == 1.0

    def test_case_insensitive(self):
        assert _match_score("lakers", "LAKERS") == 1.0

    def test_substring_containment(self):
        # "Chiefs" in "Kansas City Chiefs" → high score
        score = _match_score("Chiefs", "Kansas City Chiefs")
        assert score >= 0.85

    def test_substring_reverse(self):
        # "Kansas City Chiefs" contains "Chiefs"
        score = _match_score("Kansas City Chiefs", "Chiefs")
        assert score >= 0.85

    def test_no_match(self):
        score = _match_score("Chiefs", "New York Yankees")
        assert score < MATCH_THRESHOLD

    def test_similar_names(self):
        score = _match_score("LA Lakers", "Los Angeles Lakers")
        assert score >= MATCH_THRESHOLD

    def test_empty_query(self):
        assert _match_score("", "Lakers") == 0.0

    def test_empty_candidate(self):
        assert _match_score("Lakers", "") == 0.0

    def test_both_empty(self):
        assert _match_score("", "") == 0.0


# ============================================================
# Best Matches
# ============================================================


class TestBestMatches:
    def test_filters_by_threshold(self):
        candidates = [
            {"name": "Kansas City Chiefs"},
            {"name": "Chicago Bears"},
            {"name": "Green Bay Packers"},
        ]
        results = _best_matches("Chiefs", candidates, "name")
        assert len(results) == 1
        assert results[0]["name"] == "Kansas City Chiefs"

    def test_sorts_by_score(self):
        candidates = [
            {"name": "New York Giants"},
            {"name": "New York Knicks"},
            {"name": "Knicks"},
        ]
        results = _best_matches("Knicks", candidates, "name")
        # "Knicks" exact match should be first
        assert results[0]["name"] == "Knicks"

    def test_respects_limit(self):
        candidates = [{"name": f"Team {i}"} for i in range(20)]
        # With substring matching on "Team"
        results = _best_matches("Team", candidates, "name", limit=3)
        assert len(results) <= 3

    def test_empty_candidates(self):
        results = _best_matches("Lakers", [], "name")
        assert results == []


# ============================================================
# Mapping Tables
# ============================================================


class TestMappingTables:
    def test_kalshi_series_contains_us_sports(self):
        us_sports = {"nfl", "nba", "mlb", "nhl", "wnba", "cfb", "cbb"}
        assert us_sports.issubset(set(KALSHI_SERIES.keys()))

    def test_kalshi_series_contains_football(self):
        football_sports = {"epl", "ucl", "laliga", "bundesliga", "seriea", "ligue1", "mls"}
        assert football_sports.issubset(set(KALSHI_SERIES.keys()))

    def test_worldcup_on_both_venues(self):
        # FIFA World Cup 2026 markets live in dedicated Kalshi series and a
        # dedicated Polymarket sport code (fifwc); neither is reachable via
        # keyword search alone.
        assert KALSHI_SERIES["worldcup"] == "KXWCGAME"
        assert POLYMARKET_SPORTS["worldcup"] == "fifwc"

    def test_kalshi_series_values_are_strings(self):
        for series in KALSHI_SERIES.values():
            assert isinstance(series, str)
            assert series.startswith("KX")

    def test_scoreboard_sports(self):
        assert {"nfl", "nba", "mlb", "nhl", "wnba", "cfb", "cbb"} == SCOREBOARD_SPORTS

    def test_scoreboard_sports_have_kalshi_series(self):
        # Every ESPN scoreboard sport should have a Kalshi series mapping
        assert SCOREBOARD_SPORTS.issubset(set(KALSHI_SERIES.keys()))


# ============================================================
# Price Normalization (no mocking needed)
# ============================================================


class TestNormalizePrice:
    def test_polymarket_price(self):
        result = _normalize_price(0.65, "polymarket")
        assert abs(result["implied_probability"] - 0.65) < 0.001
        assert result["american"] < 0  # Favorite
        assert result["decimal"] > 1
        assert result["source"] == "polymarket"

    def test_kalshi_price_0_to_100(self):
        # Kalshi returns 0-100 integers
        result = _normalize_price(65, "kalshi")
        assert abs(result["implied_probability"] - 0.65) < 0.001
        assert result["source"] == "kalshi"

    def test_kalshi_price_0_to_1(self):
        # Also handle 0-1 format
        result = _normalize_price(0.65, "kalshi")
        assert abs(result["implied_probability"] - 0.65) < 0.001

    def test_espn_american_negative(self):
        # -150 → 60% implied probability
        result = _normalize_price(-150, "espn")
        assert abs(result["implied_probability"] - 0.6) < 0.001
        assert result["source"] == "espn"

    def test_espn_american_positive(self):
        # +130 → ~43.5% implied probability
        result = _normalize_price(130, "espn")
        assert abs(result["implied_probability"] - 0.4348) < 0.001

    def test_unknown_source(self):
        result = _normalize_price(0.5, "unknown")
        assert result["implied_probability"] == 0.0

    def test_edge_case_zero_prob(self):
        result = _normalize_price(0, "polymarket")
        assert result["implied_probability"] == 0

    def test_edge_case_one_prob(self):
        result = _normalize_price(1.0, "polymarket")
        assert result["implied_probability"] == 1.0


# ============================================================
# Normalize Price CLI Command
# ============================================================


class TestNormalizePriceCommand:
    def test_valid_polymarket(self):
        result = normalize_price({"params": {"price": 0.65, "source": "polymarket"}})
        assert result["status"] is True
        assert abs(result["data"]["implied_probability"] - 0.65) < 0.001

    def test_valid_kalshi(self):
        result = normalize_price({"params": {"price": 65, "source": "kalshi"}})
        assert result["status"] is True

    def test_valid_espn(self):
        result = normalize_price({"params": {"price": -150, "source": "espn"}})
        assert result["status"] is True

    def test_invalid_source(self):
        result = normalize_price({"params": {"price": 0.5, "source": "draftkings"}})
        assert result["status"] is False

    def test_invalid_price(self):
        result = normalize_price({"params": {"price": "abc", "source": "polymarket"}})
        assert result["status"] is False


# ============================================================
# Success Partial
# ============================================================


class TestSuccessPartial:
    def test_no_warnings(self):
        result = _success_partial({"key": "value"}, [], "msg")
        assert result["status"] is True
        assert "warnings" not in result["data"]

    def test_with_warnings(self):
        result = _success_partial({"key": "value"}, ["oops"], "msg")
        assert result["status"] is True
        assert result["data"]["warnings"] == ["oops"]


# ============================================================
# Extract Games from Scoreboard
# ============================================================


class TestExtractGames:
    def test_extracts_from_valid_scoreboard(self):
        scoreboard = {
            "status": True,
            "data": {
                "events": [
                    {
                        "id": "401234567",
                        "name": "Los Angeles Lakers at Boston Celtics",
                        "short_name": "LAL @ BOS",
                        "start_time": "2025-02-26T00:00:00Z",
                        "status": "scheduled",
                        "status_detail": "7:30 PM ET",
                        "competitors": [
                            {
                                "team": {"name": "Boston Celtics", "abbreviation": "BOS", "id": "2"},
                                "home_away": "home",
                            },
                            {
                                "team": {"name": "Los Angeles Lakers", "abbreviation": "LAL", "id": "13"},
                                "home_away": "away",
                            },
                        ],
                        "odds": {"home_odds": "-150", "away_odds": "+130"},
                    }
                ]
            },
        }
        games = _extract_games("nba", scoreboard)
        assert len(games) == 1
        assert games[0]["sport"] == "nba"
        assert games[0]["event_id"] == "401234567"
        assert games[0]["home"]["name"] == "Boston Celtics"
        assert games[0]["away"]["name"] == "Los Angeles Lakers"

    def test_empty_events(self):
        scoreboard = {"status": True, "data": {"events": []}}
        games = _extract_games("nba", scoreboard)
        assert games == []

    def test_failed_response(self):
        scoreboard = {"status": False, "data": None, "message": "Error"}
        games = _extract_games("nba", scoreboard)
        assert games == []


# ============================================================
# Mocked: Schedule Fetching
# ============================================================


class TestFetchScheduleMocked:
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_fetch_schedule_returns_games(self, mock_load):
        mock_mod = MagicMock()
        mock_mod.get_scoreboard.return_value = {
            "status": True,
            "data": {
                "events": [
                    {
                        "id": "123",
                        "name": "Game 1",
                        "short_name": "G1",
                        "start_time": "2025-02-26",
                        "status": "scheduled",
                        "status_detail": "",
                        "competitors": [
                            {"team": {"name": "Team A", "abbreviation": "TA", "id": "1"}, "home_away": "home"},
                            {"team": {"name": "Team B", "abbreviation": "TB", "id": "2"}, "home_away": "away"},
                        ],
                        "odds": {},
                    }
                ]
            },
        }
        mock_load.return_value = mock_mod

        from sports_skills.markets._connector import _fetch_schedule

        games = _fetch_schedule("nba", None)
        assert len(games) == 1
        assert games[0]["home"]["name"] == "Team A"
        assert games[0]["away"]["name"] == "Team B"

    @patch("sports_skills.markets._connector._load_sport_module")
    def test_fetch_schedule_handles_failure(self, mock_load):
        mock_load.return_value = None

        from sports_skills.markets._connector import _fetch_schedule

        games = _fetch_schedule("nba", None)
        assert games == []


# ============================================================
# Mocked: Search Entity
# ============================================================


class TestSearchEntityMocked:
    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    def test_search_entity_combines_results(self, mock_kalshi, mock_poly, mock_prophetx):
        mock_kalshi.return_value = [
            {"source": "kalshi", "title": "Lakers vs Celtics", "event_ticker": "EVT1", "markets": []}
        ]
        mock_poly.return_value = [{"source": "polymarket", "title": "Lakers Game", "market_id": "MKT1", "outcomes": []}]
        mock_prophetx.return_value = [
            {"source": "prophetx", "title": "Lakers at Celtics", "event_id": 1, "markets": []}
        ]

        result = search_entity({"params": {"query": "Lakers"}})
        assert result["status"] is True
        assert result["data"]["total_results"] == 3
        assert len(result["data"]["kalshi"]) == 1
        assert len(result["data"]["polymarket"]) == 1
        assert len(result["data"]["prophetx"]) == 1

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    def test_search_entity_partial_failure(self, mock_kalshi, mock_poly, mock_prophetx):
        mock_kalshi.side_effect = Exception("Kalshi down")
        mock_poly.return_value = [{"source": "polymarket", "title": "Lakers Game", "market_id": "MKT1", "outcomes": []}]
        mock_prophetx.side_effect = Exception("ProphetX down")

        result = search_entity({"params": {"query": "Lakers"}})
        assert result["status"] is True
        assert len(result["data"]["polymarket"]) == 1
        assert result["data"]["prophetx"] == []
        assert "warnings" in result["data"]

    @pytest.mark.parametrize(
        "written, kalshi, novig",
        [("serie-a", "seriea", "seriea"), ("La Liga", "laliga", "laliga"), ("soccer", "football", None)],
    )
    def test_search_entity_reads_a_league_however_it_is_written(self, written, kalshi, novig):
        venues = {v: MagicMock(return_value=[]) for v in ("kalshi", "polymarket", "prophetx", "novig", "gemini")}
        with patch.multiple("sports_skills.markets._connector", **{f"_search_{v}": m for v, m in venues.items()}):
            search_entity({"params": {"query": "Inter", "sport": written}})
        assert venues["kalshi"].call_args.args[1] == kalshi
        assert venues["novig"].call_args.args[1] == novig
        # ProphetX files American football under "football".
        assert venues["prophetx"].call_args.args[1] == ("soccer" if kalshi == "football" else kalshi)

    def test_a_schedule_asked_for_soccer_names_the_commands_that_have_it(self):
        message = get_sport_schedule({"params": {"sport": "soccer"}})["message"]
        assert "football" in message and "get_team_schedule" in message

    def test_search_entity_missing_query(self):
        result = search_entity({"params": {}})
        assert result["status"] is False


# ============================================================
# Mocked: ProphetX search adapter (odds passthrough)
# ============================================================


def _prophetx_normalized_market(selections_available: bool) -> dict:
    market = {
        "event_id": 19742,
        "event_name": "Bengals at Eagles",
        "event_scheduled": "2026-08-16T17:00:00Z",
        "tournament": "NFL",
        "market_key": "19742:219",
        "name": "Moneyline",
        "type": "moneyline",
        "total_stake": 7156.79,
        "selections_available": selections_available,
        "outcomes": [],
    }
    if selections_available:
        market["outcomes"] = [
            {
                "id": 4,
                "name": "",
                "selections": {
                    "odds_american": -150,
                    "implied_probability": 0.6,
                    "_raw": {"displayName": "Eagles -150"},
                },
            },
            {
                "id": 5,
                "name": "",
                "selections": [
                    {
                        "odds_american": 130,
                        "implied_probability": 0.4348,
                        "_raw": {"displayName": "Bengals +130"},
                    }
                ],
            },
        ]
    return market


class TestSearchProphetxMocked:
    @patch("sports_skills.prophetx.search_markets")
    def test_surfaces_top_of_book_odds_when_book_exists(self, mock_search):
        mock_search.return_value = {
            "status": True,
            "data": {"markets": [_prophetx_normalized_market(True)]},
        }
        results = _search_prophetx("Eagles", "nfl")
        assert len(results) == 1
        event = results[0]
        assert "note" not in event
        assert event["markets"][0]["outcomes"] == [
            {"outcome": "Eagles -150", "odds_american": -150, "implied_probability": 0.6},
            {"outcome": "Bengals +130", "odds_american": 130, "implied_probability": 0.4348},
        ]

    @patch("sports_skills.prophetx.search_markets")
    def test_flags_events_without_public_book(self, mock_search):
        mock_search.return_value = {
            "status": True,
            "data": {"markets": [_prophetx_normalized_market(False)]},
        }
        results = _search_prophetx("Eagles", "nfl")
        assert len(results) == 1
        assert "no public order book" in results[0]["note"]
        assert results[0]["markets"][0]["outcomes"] == []


    @patch("sports_skills.markets._connector._fetch_all_schedules")
    @patch("sports_skills.markets._connector._run_parallel")
    def test_a_slate_reads_only_each_leagues_own_games(self, mock_parallel, mock_schedules):
        mock_schedules.return_value = (
            [{"sport": "nfl", "event_id": "1", "name": "Bengals at Eagles", "status": "not_started",
              "home": {"name": "Philadelphia Eagles"}, "away": {"name": "Cincinnati Bengals"}}],
            [],
        )
        mock_parallel.side_effect = lambda calls: [(call(), None) for call in calls]
        empty = {"status": True, "data": {"markets": []}}
        with patch("sports_skills.prophetx.search_markets", return_value=empty) as search, patch(
            "sports_skills.markets._connector._search_kalshi", return_value=[]
        ), patch("sports_skills.markets._connector._search_polymarket", return_value=[]), patch(
            "sports_skills.markets._connector._search_novig", return_value=[]
        ), patch("sports_skills.markets._connector._search_gemini", return_value=[]):
            assert get_todays_markets({"params": {"sport": "nfl"}})["status"] is True
        search.assert_called_once()
        assert search.call_args.kwargs["games_only"] is True


# ============================================================
# Mocked: Get Todays Markets
# ============================================================


class TestGetTodaysMarketsMocked:
    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_returns_dashboard(self, mock_schedules, mock_kalshi, mock_poly, mock_prophetx):
        mock_schedules.return_value = (
            [
                {
                    "sport": "nba",
                    "event_id": "123",
                    "name": "Lakers at Celtics",
                    "short_name": "LAL @ BOS",
                    "start_time": "",
                    "status": "scheduled",
                    "status_detail": "",
                    "home": {"name": "Boston Celtics", "abbreviation": "BOS", "id": "2"},
                    "away": {"name": "Los Angeles Lakers", "abbreviation": "LAL", "id": "13"},
                    "espn_odds": {},
                }
            ],
            [],
        )
        mock_kalshi.return_value = []
        mock_poly.return_value = []

        result = get_todays_markets({"params": {"sport": "nba"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1
        assert result["data"]["markets_searched"] is True

    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_no_games(self, mock_schedules):
        mock_schedules.return_value = ([], [])

        result = get_todays_markets({"params": {"sport": "nba"}})
        assert result["status"] is True
        assert result["data"]["count"] == 0
        assert result["data"]["markets_searched"] is False

    def test_invalid_sport(self):
        result = get_todays_markets({"params": {"sport": "cricket"}})
        assert result["status"] is False


# ============================================================
# Mocked: Get Sport Schedule
# ============================================================


class TestGetSportScheduleMocked:
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_single_sport(self, mock_schedules):
        mock_schedules.return_value = (
            [{"sport": "nba", "event_id": "1", "name": "Game"}],
            [],
        )
        result = get_sport_schedule({"params": {"sport": "nba"}})
        assert result["status"] is True
        assert result["data"]["count"] == 1

    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_all_reads_every_sport_like_the_odds_board(self, mock_schedules):
        mock_schedules.return_value = ([], [])
        for sport in ("all", "ALL", None):
            result = get_sport_schedule({"params": {"sport": sport}})
            assert result["status"] is True, result["message"]
            mock_schedules.assert_called_with(sorted(SCOREBOARD_SPORTS), None)

    def test_invalid_sport(self):
        result = get_sport_schedule({"params": {"sport": "curling"}})
        assert result["status"] is False


# ============================================================
# Observed scores survive schedule extraction
# ============================================================

_NO_SCORE = object()  # competitor carries no "score" key at all

# Synthetic in-game points (home, away) in the sport modules' string shape.
_LIVE_SCORES = {
    "nfl": ("13", "6"),
    "nba": ("88", "91"),
    "mlb": ("4", "2"),
    "nhl": ("3", "1"),
    "wnba": ("55", "60"),
    "cfb": ("24", "27"),
    "cbb": ("33", "29"),
}


def _scored_competitor(sport, side, score):
    competitor = {
        "home_away": side,
        "team": {
            "name": f"{sport.upper()} {side.title()} Club",
            "abbreviation": side.upper()[:3],
            "id": f"{sport}-{side}",
        },
    }
    if score is not _NO_SCORE:
        competitor["score"] = score
    return competitor


def _scored_scoreboard(sport):
    """Synthetic get_scoreboard response: a live, halftime, final and scheduled game."""
    live_home, live_away = _LIVE_SCORES[sport]
    rows = [
        ("live", "in_progress", "2nd 4:12", live_home, live_away),
        ("half", "in_progress", "Halftime", "0", 0),
        ("final", "final", "Final", "17", "0"),
        ("sched", "scheduled", "7:30 PM ET", _NO_SCORE, None),
    ]
    events = [
        {
            "id": f"{sport}-{suffix}",
            "name": f"{sport.upper()} Away Club at {sport.upper()} Home Club",
            "short_name": "AWA @ HOM",
            "start_time": "2026-11-01T18:00Z",
            "status": status,
            "status_detail": detail,
            "competitors": [_scored_competitor(sport, "home", home), _scored_competitor(sport, "away", away)],
            "odds": {"home_odds": "-150", "away_odds": "+130", "provider": "Synthetic Book"},
        }
        for suffix, status, detail, home, away in rows
    ]
    return {"status": True, "data": {"events": events}}


def _assert_observed_scores(games, sport):
    events = _scored_scoreboard(sport)["data"]["events"]
    sport_games = [game for game in games if game["sport"] == sport]
    assert [game["event_id"] for game in sport_games] == [event["id"] for event in events]
    for game, event in zip(sport_games, events):
        assert (game["status"], game["status_detail"]) == (event["status"], event["status_detail"])
        assert game["espn_odds"] == event["odds"]
        for competitor in event["competitors"]:
            entry = game[competitor["home_away"]]
            team = competitor["team"]
            assert (entry["name"], entry["abbreviation"], entry["id"]) == (
                team["name"],
                team["abbreviation"],
                team["id"],
            )
            observed = competitor.get("score", _NO_SCORE)
            where = (sport, game["event_id"], competitor["home_away"])
            if observed is _NO_SCORE or observed is None:
                # Unknown stays unknown: never invented as 0 or "".
                assert entry.get("score") is None, where
            else:
                # Exact value and type: "0" and 0 are observed scores, not blanks.
                score = entry.get("score")
                assert (score, type(score)) == (observed, type(observed)), where


class TestObservedScores:
    @pytest.mark.parametrize("sport", sorted(SCOREBOARD_SPORTS))
    def test_extract_games_keeps_each_sides_score(self, sport):
        _assert_observed_scores(_extract_games(sport, _scored_scoreboard(sport)), sport)

    def test_public_schedule_keeps_scores_for_every_sport(self):
        import sports_skills.markets as markets

        with ExitStack() as stack:
            providers = {
                sport: stack.enter_context(
                    patch(f"sports_skills.{sport}.get_scoreboard", return_value=_scored_scoreboard(sport))
                )
                for sport in sorted(SCOREBOARD_SPORTS)
            }
            result = markets.get_sport_schedule(date="2026-11-01")

        assert result["status"] is True
        assert "warnings" not in result["data"]
        assert result["data"]["count"] == 4 * len(SCOREBOARD_SPORTS)
        for sport, provider in providers.items():
            provider.assert_called_once_with(date="2026-11-01")
            _assert_observed_scores(result["data"]["games"], sport)


# ============================================================
# Mocked: Compare Odds
# ============================================================


class TestCompareOddsMocked:
    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_compare_odds_pipeline(self, mock_load, mock_kalshi, mock_poly, mock_prophetx):
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = {
            "status": True,
            "data": {
                "competitors": [
                    {"team": {"name": "Boston Celtics"}, "home_away": "home"},
                    {"team": {"name": "Los Angeles Lakers"}, "home_away": "away"},
                ],
                "odds": {"home_odds": -150, "away_odds": 130},
            },
        }
        mock_load.return_value = mock_mod
        mock_kalshi.return_value = []
        mock_poly.return_value = [
            {
                "source": "polymarket",
                "title": "Celtics vs Lakers",
                "market_id": "M1",
                "outcomes": [
                    {"token_id": "T1", "outcome": "Yes", "price": 0.62},
                    {"token_id": "T2", "outcome": "No", "price": 0.38},
                ],
            }
        ]
        mock_prophetx.return_value = []

        result = compare_odds({"params": {"sport": "nba", "event_id": "123"}})
        assert result["status"] is True
        assert result["data"]["home_team"] == "Boston Celtics"
        assert result["data"]["away_team"] == "Los Angeles Lakers"
        assert "espn_odds" in result["data"]

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_only_game_moneylines_price_sides(self, mock_load, mock_kalshi, mock_poly, mock_prophetx):
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = {
            "status": True,
            "data": {
                "game_info": {"start_time": "2026-01-15T00:30Z"},
                "competitors": [
                    {"team": {"name": "Boston Celtics"}, "home_away": "home"},
                    {"team": {"name": "Los Angeles Lakers"}, "home_away": "away"},
                ],
                "odds": {},
            },
        }
        mock_load.return_value = mock_mod
        mock_kalshi.return_value = []
        mock_poly.return_value = [
            {
                "source": "polymarket",
                "title": "Celtics vs. Lakers",
                "market_id": "M1",
                "slug": "nba-lal-bos-2026-01-15",
                "sports_market_type": "moneyline",
                "outcomes": [
                    {"token_id": "T1", "outcome": "Celtics", "price": 0.61},
                    {"token_id": "T2", "outcome": "Lakers", "price": 0.42},
                ],
            },
            {
                "source": "polymarket",
                "title": "Will there be a run scored in the first inning?",
                "market_id": "M2",
                "slug": "nba-lal-bos-2026-01-15-first-inning-run",
                "sports_market_type": "",
                "outcomes": [
                    {"token_id": "T3", "outcome": "Yes", "price": 0.5},
                    {"token_id": "T4", "outcome": "No", "price": 0.5},
                ],
            },
        ]
        mock_prophetx.return_value = [
            {
                "source": "prophetx",
                "event_id": 19742,
                "title": "Lakers at Celtics",
                "scheduled": "2026-01-15T00:30:00Z",
                "markets": [
                    {
                        "market_key": "19742:219",
                        "title": "Moneyline",
                        "type": "moneyline",
                        "selections_available": True,
                        "outcomes": [
                            {"outcome": "Celtics -150", "odds_american": -150, "implied_probability": 0.6},
                            {"outcome": "Lakers +130", "odds_american": 130, "implied_probability": 0.4348},
                        ],
                    },
                    {
                        "market_key": "19742:263",
                        "title": "1st Half Moneyline",
                        "type": "moneyline",
                        "selections_available": True,
                        "outcomes": [
                            {"outcome": "Celtics 1H -120", "odds_american": -120, "implied_probability": 0.5455}
                        ],
                    },
                    {
                        "market_key": "19742:258",
                        "title": "Total Points",
                        "type": "total",
                        "selections_available": True,
                        "outcomes": [{"outcome": "Over 220", "odds_american": -110, "implied_probability": 0.5238}],
                    },
                ],
            }
        ]

        result = compare_odds({"params": {"sport": "nba", "event_id": "123"}})
        assert result["status"] is True
        side_prices = result["data"]["side_prices"]
        # Exactly the two full-game moneylines price sides: the first-inning
        # Yes/No market, the 1st-half moneyline (0.5455) and the total (0.5238)
        # stay out. "Lakers +130" does not name the away team closely enough.
        home = [(q["venue"], q["implied_probability"], q["market_id"]) for q in side_prices["home"]["quotes"]]
        away = [(q["venue"], q["implied_probability"], q["market_id"]) for q in side_prices["away"]["quotes"]]
        assert home == [("polymarket", 0.61, "M1"), ("prophetx", 0.6, "19742:219")]
        assert away == [("polymarket", 0.42, "M1")]
        # Listed, not ranked or pooled.
        assert result["data"]["arbitrage_check"] is None
        assert side_prices["home"]["lowest_reference"] is None
        assert result["data"]["ranking_status"] == "insufficient_evidence"

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_low_cross_venue_composite_is_not_an_arbitrage(self, mock_load, mock_kalshi, mock_poly, mock_prophetx):
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = {
            "status": True,
            "data": {
                "game_info": {"start_time": "2026-01-15T00:30Z"},
                "competitors": [
                    {"team": {"name": "Home Team"}, "home_away": "home"},
                    {"team": {"name": "Away Team"}, "home_away": "away"},
                ],
                "odds": {"home_odds": 150, "away_odds": -233.333333},
            },
        }
        mock_load.return_value = mock_mod
        mock_kalshi.return_value = []
        mock_poly.return_value = [
            {
                "sports_market_type": "moneyline",
                "slug": "nba-away-home-2026-01-15",
                "outcomes": [
                    {"outcome": "Home Team", "price": 0.7},
                    {"outcome": "Away Team", "price": 0.4},
                ],
            }
        ]
        mock_prophetx.return_value = []

        result = compare_odds({"params": {"sport": "nba", "event_id": "123"}})
        data = result["data"]

        # ESPN home 0.40 + Polymarket away 0.40 = 0.80 looks like an arbitrage,
        # but nothing proves the two venues settle and observe alike: both
        # quotes stay listed, and none is ranked or pooled.
        home = [(q["venue"], q["implied_probability"]) for q in data["side_prices"]["home"]["quotes"]]
        away = [(q["venue"], q["implied_probability"]) for q in data["side_prices"]["away"]["quotes"]]
        assert home == [("espn", pytest.approx(0.4, abs=1e-4)), ("polymarket", 0.7)]
        assert away == [("espn", pytest.approx(0.7, abs=1e-4)), ("polymarket", 0.4)]
        assert data["arbitrage_check"] is None
        assert data["side_prices"]["home"]["lowest_reference"] is None
        assert data["side_prices"]["away"]["lowest_reference"] is None
        assert data["ranking_status"] == "insufficient_evidence"
        assert sorted(data["completeness"]["usable_sources"]) == ["espn", "polymarket"]

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_multiple_polymarket_moneylines_do_not_join_one_arb_pool(
        self, mock_load, mock_kalshi, mock_poly, mock_prophetx
    ):
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = {
            "status": True,
            "data": {
                "game_info": {"start_time": "2026-01-15T00:30Z"},
                "competitors": [
                    {"team": {"name": "Boston Celtics"}, "home_away": "home"},
                    {"team": {"name": "Los Angeles Lakers"}, "home_away": "away"},
                ],
                "odds": {},
            },
        }
        mock_load.return_value = mock_mod
        mock_kalshi.return_value = []
        mock_prophetx.return_value = []
        mock_poly.return_value = [
            {
                "market_id": "date-1",
                "slug": "nba-lal-bos-2026-01-15",
                "sports_market_type": "moneyline",
                "outcomes": [
                    {"outcome": "Celtics", "price": 0.6},
                    {"outcome": "Lakers", "price": 0.4},
                ],
            },
            {
                "market_id": "date-2",
                "slug": "nba-lal-bos-2026-01-14",
                "sports_market_type": "moneyline",
                "outcomes": [
                    {"outcome": "Celtics", "price": 0.65},
                    {"outcome": "Lakers", "price": 0.35},
                ],
            },
        ]

        result = compare_odds({"params": {"sport": "nba", "event_id": "123"}})

        assert result["data"]["arbitrage_check"] is None
        assert any("multiple Polymarket moneylines" in warning for warning in result["data"]["warnings"])

    def test_binary_soccer_moneylines_do_not_join_arb_pool(self):
        outcomes, warning = _polymarket_arb_outcomes(
            [
                {
                    "market_id": "home-contract",
                    "sports_market_type": "moneyline",
                    "outcomes": [{"outcome": "Yes", "price": 0.4}, {"outcome": "No", "price": 0.6}],
                }
            ]
        )

        assert outcomes == []
        assert warning is not None
        assert "binary Polymarket moneyline" in warning

    def test_incomplete_three_way_moneyline_is_rejected(self):
        outcomes, warning = _polymarket_arb_outcomes(
            [
                {
                    "sports_market_type": "moneyline",
                    "outcomes": [
                        {"outcome": "Home", "price": 0.4},
                        {"outcome": "Draw", "price": None},
                        {"outcome": "Away", "price": 0.45},
                    ],
                }
            ]
        )
        assert outcomes == []
        assert warning == "Skipped incomplete Polymarket moneyline."

    def test_non_numeric_moneyline_price_is_rejected(self):
        outcomes, warning = _polymarket_arb_outcomes(
            [
                {
                    "sports_market_type": "moneyline",
                    "outcomes": [
                        {"outcome": "Home", "price": "0.4"},
                        {"outcome": "Away", "price": 0.6},
                    ],
                }
            ]
        )
        assert outcomes == []
        assert warning == "Skipped invalid Polymarket moneyline prices."

    def test_duplicate_or_blank_moneyline_labels_are_rejected(self):
        for labels in (("Home", "Home"), ("", "Away")):
            outcomes, warning = _polymarket_arb_outcomes(
                [
                    {
                        "sports_market_type": "moneyline",
                        "outcomes": [
                            {"outcome": labels[0], "price": 0.4},
                            {"outcome": labels[1], "price": 0.6},
                        ],
                    }
                ]
            )
            assert outcomes == []
            assert warning == "Skipped invalid Polymarket moneyline outcome labels."

    def test_any_binary_yes_or_no_label_is_rejected(self):
        outcomes, warning = _polymarket_arb_outcomes(
            [
                {
                    "sports_market_type": "moneyline",
                    "outcomes": [
                        {"outcome": "Yes", "price": 0.4},
                        {"outcome": "Draw", "price": 0.6},
                    ],
                }
            ]
        )
        assert outcomes == []
        assert warning is not None
        assert "binary Polymarket moneyline" in warning

    def test_missing_sport(self):
        result = compare_odds({"params": {"event_id": "123"}})
        assert result["status"] is False

    def test_missing_event_id(self):
        result = compare_odds({"params": {"sport": "nba"}})
        assert result["status"] is False


def _compare_prophetx_at(scheduled, espn_start="2026-01-15T00:30Z"):
    """compare_odds for an ESPN Lakers @ Celtics game against one ProphetX event."""
    mock_mod = MagicMock()
    mock_mod.get_game_summary.return_value = {
        "status": True,
        "data": {
            "game_info": {"start_time": espn_start},
            "competitors": [
                {"team": {"name": "Boston Celtics"}, "home_away": "home"},
                {"team": {"name": "Los Angeles Lakers"}, "home_away": "away"},
            ],
            "odds": {},
        },
    }
    event = {
        "source": "prophetx",
        "event_id": 19742,
        "title": "Lakers at Celtics",
        "scheduled": scheduled,
        "markets": [
            {
                "market_key": "19742:219",
                "title": "Moneyline",
                "type": "moneyline",
                "selections_available": True,
                # Full team names so BOTH legs map to a side; "Lakers +130"
                # falls below MATCH_THRESHOLD against "Los Angeles Lakers".
                "outcomes": [
                    {"outcome": "Boston Celtics", "odds_american": -150, "implied_probability": 0.6},
                    {"outcome": "Los Angeles Lakers", "odds_american": 130, "implied_probability": 0.4348},
                ],
            }
        ],
    }
    with (
        patch("sports_skills.markets._connector._load_sport_module", return_value=mock_mod),
        patch("sports_skills.markets._connector._search_kalshi", return_value=[]),
        patch("sports_skills.markets._connector._search_polymarket", return_value=[]),
        patch("sports_skills.markets._connector._search_prophetx", return_value=[event]),
    ):
        return compare_odds({"params": {"sport": "nba", "event_id": "123"}})["data"]


def _prophetx_quotes(data):
    return [q for side in ("home", "away") for q in data["side_prices"][side]["quotes"] if q["venue"] == "prophetx"]


@pytest.mark.parametrize(
    "scheduled",
    ["2026-01-16T00:30:00Z", "2026-01-14T00:30:00Z"],
    ids=["next-day", "previous-day"],
)
def test_prophetx_adjacent_day_same_teams_never_prices(scheduled):
    # UTC/ET day sets of games exactly one day apart still share a day.
    data = _compare_prophetx_at(scheduled)
    assert _prophetx_quotes(data) == []
    for side in ("home", "away"):
        lowest = data["side_prices"][side]["lowest_reference"]
        assert lowest is None or lowest["venue"] != "prophetx"
    assert data["sources"]["prophetx"]["outcome"] == "unmatched"
    assert "ProphetX event" in data["sources"]["prophetx"]["detail"]


@pytest.mark.parametrize(
    "espn_start, scheduled",
    [
        pytest.param("2026-10-20T17:05:00Z", "2026-10-20T22:05:00Z", id="doubleheader-other-game-only"),
        pytest.param("2026-10-20T03:00:00Z", "2026-10-20T14:00:00Z", id="same-utc-day-11h"),
        pytest.param("2026-10-20T16:00:00Z", "2026-10-21T04:00:00Z", id="next-utc-day-12h"),
    ],
)
def test_prophetx_same_teams_at_other_start_never_prices(espn_start, scheduled):
    # Same teams, same or adjacent day, different start instant: a different game.
    data = _compare_prophetx_at(scheduled, espn_start)
    assert _prophetx_quotes(data) == []
    for side in ("home", "away"):
        lowest = data["side_prices"][side]["lowest_reference"]
        assert lowest is None or lowest["venue"] != "prophetx"
    assert data["sources"]["prophetx"]["outcome"] == "unmatched"
    assert "ProphetX event" in data["sources"]["prophetx"]["detail"]


@pytest.mark.parametrize(
    "scheduled",
    ["2026-01-15T00:30:00Z", "2026-01-14T19:30:00-05:00"],
    ids=["same-instant-utc", "same-instant-other-offset"],
)
def test_prophetx_same_instant_overnight_game_prices(scheduled):
    data = _compare_prophetx_at(scheduled)
    assert data["sources"]["prophetx"]["outcome"] == "ok"
    assert sorted(q["implied_probability"] for q in _prophetx_quotes(data)) == [0.4348, 0.6]


# ============================================================
# Mocked: Evaluate Market
# ============================================================


class TestEvaluateMarketMocked:
    """`evaluate_market` refuses a bet it cannot prove is the one you asked for.

    These three cases used to assert the opposite. Each encoded a way the old
    body substituted a different proposition for the requested one, and the
    assertions below are the same scenarios with the correct answers.
    """

    @staticmethod
    def _summary():
        return {
            "status": True,
            "data": {
                "game_info": {"start_time": "2026-03-02T00:30Z"},
                "competitors": [
                    {"team": {"name": "Boston Celtics", "abbreviation": "BOS"}, "home_away": "home"},
                    {"team": {"name": "Los Angeles Lakers", "abbreviation": "LAL"}, "home_away": "away"},
                ],
                "odds": {"home_odds": -150, "away_odds": 130},
            },
        }

    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_untyped_search_hit_is_not_priced_as_the_game_moneyline(self, mock_load, mock_poly_search):
        # "Yes" @ 0.52 on an untyped one-sided market is not the Celtics'
        # moneyline. Taking the first outcome of the first search hit priced a
        # different proposition against this game's odds.
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = self._summary()
        mock_load.return_value = mock_mod
        mock_poly_search.return_value = [
            {
                "source": "polymarket",
                "title": "Celtics Game",
                "market_id": "M1",
                "outcomes": [
                    {"token_id": "T1", "outcome": "Yes", "price": 0.52},
                ],
            }
        ]

        result = evaluate_market({"params": {"sport": "nba", "event_id": "123"}})
        assert result["status"] is True
        assert result["data"]["market"] is None
        assert result["data"]["market_prob"] is None
        assert result["data"]["evaluation"] is None
        assert result["data"]["sources"]["polymarket"]["outcome"] == "unmatched"

    @patch("sports_skills.kalshi")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_ticker_that_names_no_game_is_refused(self, mock_load, mock_kalshi):
        # "KX-TEST" identifies no matchup and no date, and yes_bid is the price
        # someone will PAY you, not the ask you would buy at.
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = self._summary()
        mock_load.return_value = mock_mod
        mock_kalshi.get_market.return_value = {
            "status": True,
            "data": {"yes_bid_dollars": "0.1630", "last_price_dollars": "0.1680"},
        }

        result = evaluate_market({"params": {"sport": "nba", "event_id": "123", "kalshi_ticker": "KX-TEST"}})

        assert result["status"] is False
        assert "KXNBAGAME" in result["message"]
        mock_kalshi.get_market_orderbook.assert_not_called()

    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.kalshi")
    @patch("sports_skills.markets._connector._load_sport_module")
    def test_unusable_ticker_does_not_fall_through_to_another_market(self, mock_load, mock_kalshi, mock_poly_search):
        # A ticker the caller named explicitly is refused on its own terms.
        # Silently searching up a substitute answered a question nobody asked.
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = self._summary()
        mock_load.return_value = mock_mod
        mock_kalshi.get_market.return_value = {"status": True, "data": {"yes_bid_dollars": "0.0000"}}
        mock_poly_search.return_value = [
            {
                "source": "polymarket",
                "title": "Celtics Game",
                "market_id": "M1",
                "outcomes": [{"token_id": "T1", "outcome": "Yes", "price": 0.52}],
            }
        ]

        result = evaluate_market({"params": {"sport": "nba", "event_id": "123", "kalshi_ticker": "KX-TEST"}})

        assert result["status"] is False
        mock_poly_search.assert_not_called()

    @patch("sports_skills.markets._connector._load_sport_module")
    def test_evaluate_missing_odds(self, mock_load):
        mock_mod = MagicMock()
        mock_mod.get_game_summary.return_value = {
            "status": True,
            "data": {
                "competitors": [],
                "odds": {},
            },
        }
        mock_load.return_value = mock_mod

        result = evaluate_market({"params": {"sport": "nba", "event_id": "123"}})
        assert result["status"] is False

    def test_missing_sport(self):
        result = evaluate_market({"params": {"event_id": "123"}})
        assert result["status"] is False

    def test_missing_event_id(self):
        result = evaluate_market({"params": {"sport": "nba"}})
        assert result["status"] is False


class TestEvaluateMarketArgumentPropagation:
    """A fee the caller passes has to survive the whole way to the connector.

    `_req` drops None, which is what makes `fee_per_contract=0.0` ("I assert
    this venue charges me nothing") different from omitting it ("I don't know
    what it charges"). Dropping an explicit zero would silently turn the first
    into the second and re-introduce the free-trade assumption.
    """

    @patch("sports_skills.markets._evaluate_market")
    def test_explicit_zero_fee_reaches_the_connector(self, inner):
        import sports_skills.markets as markets

        inner.return_value = {"status": True, "data": {}, "message": ""}
        markets.evaluate_market(sport="nfl", event_id="401872947", fee_per_contract=0.0, outcome=0)

        params = inner.call_args[0][0]["params"]
        assert params["fee_per_contract"] == 0.0
        assert params["outcome"] == 0

    @patch("sports_skills.markets._evaluate_market")
    def test_omitted_fee_is_not_forwarded_as_zero(self, inner):
        import sports_skills.markets as markets

        inner.return_value = {"status": True, "data": {}, "message": ""}
        markets.evaluate_market(sport="nfl", event_id="401872947")

        params = inner.call_args[0][0]["params"]
        assert "fee_per_contract" not in params
        assert "outcome" not in params

    def test_cli_exposes_the_fee_argument(self):
        # The CLI is the primary agent surface: a parameter the Python wrapper
        # accepts but the CLI rejects is invisible to half the callers.
        from sports_skills.cli import _FLOAT_PARAMS, _REGISTRY

        evaluate = _REGISTRY["markets"]["evaluate_market"]
        assert "fee_per_contract" in evaluate["optional"]
        assert "fee_per_contract" in _FLOAT_PARAMS

    def test_cli_forwards_an_explicit_zero_fee_as_a_float(self, monkeypatch, capsys):
        # The CLI hands parsed kwargs straight to the wrapper, so a fee that is
        # not registered as a float param arrives as the string "0" — which is
        # neither the explicit zero nor the omission the wrapper distinguishes.
        import sports_skills.markets as markets
        from sports_skills import cli

        seen = {}

        def fake_evaluate_market(**kwargs):
            seen.update(kwargs)
            return {"status": True, "data": {}, "message": ""}

        monkeypatch.setattr(markets, "evaluate_market", fake_evaluate_market)
        monkeypatch.setattr(
            "sys.argv",
            [
                "sports-skills",
                "markets",
                "evaluate_market",
                "--sport=nfl",
                "--event_id=401872947",
                "--fee_per_contract=0",
            ],
        )

        cli.main()
        capsys.readouterr()

        assert seen["fee_per_contract"] == 0.0
        assert isinstance(seen["fee_per_contract"], float)


# ============================================================
# Mocked: Get Sport Markets
# ============================================================


class TestGetSportMarketsMocked:
    def test_missing_sport(self):
        result = get_sport_markets({"params": {}})
        assert result["status"] is False

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_kalshi_uses_sport_search_and_enforces_limit(self, mock_kalshi, mock_poly):
        # search_markets covers every series for the sport, so full-game
        # winner markets (KXNFLGAME) surface — not just KXNFL futures.
        mock_kalshi.search_markets.return_value = {
            "status": True,
            "data": {
                "markets": [
                    {"ticker": "KXNFLGAME-26SEP21NYGLAR-LAR"},
                    {"ticker": "KXNFLGAME-26SEP21NYGLAR-NYG"},
                    {"ticker": "KXNFL-27-LAR"},
                ]
            },
        }
        mock_poly.search_markets.return_value = {"status": True, "data": {"markets": []}}

        result = get_sport_markets({"params": {"sport": "nfl", "limit": 2}})

        mock_kalshi.search_markets.assert_called_once_with(sport="nfl", status="open", limit=2)
        mock_kalshi.get_markets.assert_not_called()
        assert result["data"]["kalshi_count"] == 2
        assert result["data"]["kalshi"][0]["ticker"] == "KXNFLGAME-26SEP21NYGLAR-LAR"

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_failed_kalshi_response_is_a_warning(self, mock_kalshi, mock_poly):
        mock_kalshi.search_markets.return_value = {"status": False, "data": None, "message": "HTTP 503 from kalshi"}
        mock_poly.search_markets.return_value = {"status": True, "data": {"markets": [{"id": "P1"}]}}

        result = get_sport_markets({"params": {"sport": "nfl"}})

        assert result["status"] is True
        assert result["data"]["kalshi_count"] == 0
        assert any("HTTP 503 from kalshi" in w for w in result["data"].get("warnings", []))

    def test_every_kalshi_code_is_known_to_the_kalshi_module(self):
        # An unknown code makes kalshi.search_markets scan the global feed.
        from sports_skills.kalshi._connector import KALSHI_SERIES as KALSHI_MODULE_SERIES

        codes = set(KALSHI_SERIES) | set(META_SPORTS["football"]["leagues"])
        assert codes <= set(KALSHI_MODULE_SERIES)


# ============================================================
# Meta-Sports (football fan-out)
# ============================================================


class TestMetaSports:
    def test_football_in_meta_sports(self):
        assert "football" in META_SPORTS
        spec = META_SPORTS["football"]
        # Each listed league must already be a real key on at least one venue,
        # otherwise the fan-out loop silently drops it.
        for league in spec["leagues"]:
            assert league in KALSHI_SERIES or league in POLYMARKET_SPORTS, league
        assert "FIFA" in spec.get("polymarket_keywords", [])
        # World Cup match markets ride along with the football fan-out.
        assert "worldcup" in spec["leagues"]

    def test_soccer_aliases_to_football(self):
        assert META_SPORT_ALIASES.get("soccer") == "football"


class TestKalshiWorldCupSeries:
    def test_kalshi_module_worldcup_series(self):
        # The kalshi module maps 'worldcup' to the full set of FIFA World Cup
        # 2026 series. Without these, search_markets falls back to a single
        # unfiltered /events page scan and never sees World Cup markets.
        from sports_skills.kalshi._connector import (
            KALSHI_SERIES as KALSHI_MODULE_SERIES,
        )

        tickers = KALSHI_MODULE_SERIES["worldcup"]
        assert "KXMENWORLDCUP" in tickers
        assert "KXWCGAME" in tickers
        assert "KXWCGROUPQUAL" in tickers
        assert all(t.startswith("KX") for t in tickers)


class TestGetSportMarketsMeta:
    """`sport="football"` should fan out across league codes AND surface
    tournament markets (FIFA World Cup) via a polymarket keyword search.
    Before this fix, `get_sport_markets --sport=football` returned 0 markets
    because neither KALSHI_SERIES nor POLYMARKET_SPORTS had a "football" key
    — the per-league EPL/UCL/etc. entries existed but only one sport key
    was consulted per call."""

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_football_fans_out_across_leagues_and_fifa_keyword(self, mock_kalshi, mock_poly):
        # Kalshi returns one market per league lookup.
        mock_kalshi.search_markets.return_value = {
            "status": True,
            "data": {"markets": [{"ticker": "MKT_K", "title": "EPL game"}]},
        }
        # Polymarket returns unique markets per call (use kwargs to vary the id
        # so we exercise the dedupe path). Fixture uses `id` to match the real
        # Polymarket payload shape — `market_id` is the renamed key applied
        # downstream in normalize_market, not present on raw search results.
        poly_call_count = {"n": 0}

        def poly_side_effect(**kwargs):
            poly_call_count["n"] += 1
            return {
                "status": True,
                "data": {"markets": [{"id": f"P{poly_call_count['n']}", "title": "x"}]},
            }

        mock_poly.search_markets.side_effect = poly_side_effect

        result = get_sport_markets({"params": {"sport": "football", "limit": 50}})

        assert result["status"] is True
        assert result["data"]["sport"] == "football"
        # 8 leagues in META_SPORTS["football"]["leagues"] (7 club leagues
        # + worldcup) → 8 kalshi calls, one per league code.
        assert mock_kalshi.search_markets.call_count == 8
        assert [c.kwargs["sport"] for c in mock_kalshi.search_markets.call_args_list] == META_SPORTS["football"][
            "leagues"
        ]
        mock_kalshi.get_markets.assert_not_called()
        # 8 league calls + 1 FIFA keyword call = 9 polymarket calls.
        assert mock_poly.search_markets.call_count == 9
        # All 8 kalshi markets surface (one per league).
        assert result["data"]["kalshi_count"] == 8
        # 9 unique polymarket ids (8 leagues + FIFA), all kept by dedupe.
        assert result["data"]["polymarket_count"] == 9

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_soccer_alias_resolves_to_football(self, mock_kalshi, mock_poly):
        mock_kalshi.search_markets.return_value = {"status": True, "data": {"markets": []}}
        mock_poly.search_markets.return_value = {"status": True, "data": {"markets": []}}

        soccer_result = get_sport_markets({"params": {"sport": "soccer"}})
        football_result = get_sport_markets({"params": {"sport": "football"}})

        # Both report the canonical "football" sport in the response.
        assert soccer_result["data"]["sport"] == "football"
        assert football_result["data"]["sport"] == "football"

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_dedupe_collapses_duplicate_polymarket_ids(self, mock_kalshi, mock_poly):
        # Kalshi unused for this assertion.
        mock_kalshi.search_markets.return_value = {"status": True, "data": {"markets": []}}
        # Every polymarket call returns the SAME market id — dedupe should keep
        # only the first occurrence even across 8 fan-out calls.
        mock_poly.search_markets.return_value = {
            "status": True,
            "data": {"markets": [{"id": "DUPE", "title": "x"}]},
        }

        result = get_sport_markets({"params": {"sport": "football"}})

        assert result["data"]["polymarket_count"] == 1

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_meta_sport_tolerates_per_venue_errors(self, mock_kalshi, mock_poly):
        # Kalshi raises on every call; polymarket keeps working.
        mock_kalshi.search_markets.side_effect = Exception("kalshi down")
        mock_poly.search_markets.return_value = {
            "status": True,
            "data": {"markets": [{"id": "P1", "title": "x"}]},
        }

        result = get_sport_markets({"params": {"sport": "football"}})

        # Partial success: status still True, kalshi empty, polymarket populated,
        # warnings list captures the kalshi failures.
        assert result["status"] is True
        assert result["data"]["kalshi_count"] == 0
        assert result["data"]["polymarket_count"] >= 1
        warnings = result["data"].get("warnings", [])
        assert any("kalshi" in w.lower() for w in warnings)

    @patch("sports_skills.polymarket")
    @patch("sports_skills.kalshi")
    def test_meta_sport_limit_caps_the_kalshi_union(self, mock_kalshi, mock_poly):
        calls = {"n": 0}

        def kalshi_side_effect(**kwargs):
            calls["n"] += 1
            return {"status": True, "data": {"markets": [{"ticker": f"K{calls['n']}"}]}}

        mock_kalshi.search_markets.side_effect = kalshi_side_effect
        mock_poly.search_markets.return_value = {"status": True, "data": {"markets": []}}

        result = get_sport_markets({"params": {"sport": "football", "limit": 3}})

        assert all(c.kwargs["limit"] == 3 for c in mock_kalshi.search_markets.call_args_list)
        assert result["data"]["kalshi_count"] == 3


# ============================================================
# Mocked: Get Live Tick (Kalshi)
# ============================================================


def _mlb_summary(event_date="2026-07-17T17:35Z"):
    """Raw ESPN summary header in the REAL MLB shape (locations + date)."""
    return {
        "header": {
            "competitions": [
                {
                    "date": event_date,
                    "status": {"type": {"shortDetail": "Mid 6th", "state": "in"}},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "team": {
                                "abbreviation": "BOS",
                                "displayName": "Boston Red Sox",
                                "location": "Boston",
                            },
                        },
                        {
                            "homeAway": "away",
                            "team": {
                                "abbreviation": "TB",
                                "displayName": "Tampa Bay Rays",
                                "location": "Tampa Bay",
                            },
                        },
                    ],
                }
            ]
        }
    }


def _winner_market(event_tail, suffix, yes_bid, status="active", last_price=0, series="KXMLBGAME"):
    """One side of a Kalshi game-winner market, in the REAL search shape:
    both sides share one location-based title; only the ticker suffix
    identifies the side."""
    return {
        "ticker": f"{series}-{event_tail}-{suffix}",
        "event_ticker": f"{series}-{event_tail}",
        "title": "Tampa Bay vs Boston Winner?",
        "subtitle": "",
        "event_title": "Tampa Bay vs Boston",
        "yes_bid": yes_bid,
        "no_bid": 100 - yes_bid if yes_bid else 0,
        "last_price": last_price,
        "volume": 1000,
        "status": status,
    }


def _game_summary(
    home_abbr,
    home_name,
    home_loc,
    away_abbr,
    away_name,
    away_loc,
    event_date="2026-07-17T17:35Z",
    short_detail="Mid 6th",
):
    """Raw ESPN summary header, parametrized over sport/teams for cross-sport tests."""
    return {
        "header": {
            "competitions": [
                {
                    "date": event_date,
                    "status": {"type": {"shortDetail": short_detail, "state": "in"}},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "team": {
                                "abbreviation": home_abbr,
                                "displayName": home_name,
                                "location": home_loc,
                            },
                        },
                        {
                            "homeAway": "away",
                            "team": {
                                "abbreviation": away_abbr,
                                "displayName": away_name,
                                "location": away_loc,
                            },
                        },
                    ],
                }
            ]
        }
    }


class TestGetLiveTickMocked:
    """`get_live_tick` fuses the ESPN summary (teams + clock) with a Kalshi home
    price, in the same top-level shape as the mock tick but source-neutral.

    The Kalshi fixtures mirror the venue's REAL payload: location-based event
    titles ("Tampa Bay vs Boston"), an identical title on both sides of the
    winner market, and the matchup encoded only in the ticker
    (date+time ET, AWAYHOME pair, optional Gn doubleheader suffix)."""

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_shape_conversion_and_game_id(self, mock_summary, mock_kalshi):
        mock_summary.return_value = _mlb_summary()
        mock_kalshi.return_value = [
            _winner_market("26JUL171335TBBOSG1", "TB", 37),
            _winner_market("26JUL171335TBBOSG1", "BOS", 63),
        ]

        result = get_live_tick({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        data = result["data"]

        # Same top-level shape as the mock tick, source-neutral price key.
        assert data["sport"] == "mlb"
        assert data["teams"]["home"] == {"abbrev": "BOS", "name": "Boston Red Sox"}
        assert data["teams"]["away"] == {"abbrev": "TB", "name": "Tampa Bay Rays"}
        assert data["game_clock"] == "Mid 6th"
        assert data["price_source"] == "kalshi"
        # HOME side selected by ticker suffix — titles are identical.
        assert data["kalshi_ticker"] == "KXMLBGAME-26JUL171335TBBOSG1-BOS"
        assert data["timestamp"].endswith("Z")
        assert data["home_price_cents"] == 63.0
        # game_id is the ESPN event_id so plays can be fetched for the same game.
        assert data["game_id"] == "401872178"

        # The winner series (KXMLBGAME) was searched, keyed on the home location.
        series, query, status = mock_kalshi.call_args[0][:3]
        assert series == "KXMLBGAME"
        assert query == "boston"
        assert status == "open"

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_doubleheader_picks_game_by_start_time(self, mock_summary, mock_kalshi):
        # ESPN event is game 1 (17:35Z == 13:35 ET); Kalshi lists both games.
        mock_summary.return_value = _mlb_summary("2026-07-17T17:35Z")
        mock_kalshi.return_value = [
            _winner_market("26JUL171910TBBOSG2", "TB", 16),
            _winner_market("26JUL171910TBBOSG2", "BOS", 83),
            _winner_market("26JUL171335TBBOSG1", "TB", 4),
            _winner_market("26JUL171335TBBOSG1", "BOS", 96),
        ]

        result = get_live_tick({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        assert result["data"]["kalshi_ticker"] == "KXMLBGAME-26JUL171335TBBOSG1-BOS"
        assert result["data"]["home_price_cents"] == 96.0

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_zero_bid_falls_back_to_last_price(self, mock_summary, mock_kalshi):
        mock_summary.return_value = _mlb_summary()
        mock_kalshi.return_value = [
            _winner_market("26JUL171335TBBOSG1", "TB", 0, last_price=1),
            _winner_market("26JUL171335TBBOSG1", "BOS", 0, last_price=99),
        ]

        result = get_live_tick({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        assert result["data"]["home_price_cents"] == 99.0

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_no_kalshi_market_errors(self, mock_summary, mock_kalshi):
        mock_summary.return_value = _mlb_summary()
        mock_kalshi.return_value = []

        result = get_live_tick({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is False

    def test_missing_sport(self):
        assert get_live_tick({"params": {"event_id": "1"}})["status"] is False

    def test_missing_event_id(self):
        assert get_live_tick({"params": {"sport": "nfl"}})["status"] is False

    def test_unknown_sport(self):
        assert get_live_tick({"params": {"sport": "cricket", "event_id": "1"}})["status"] is False


class TestParseKalshiEventTail:
    def test_doubleheader_tail(self):
        start, pair, game_num = _parse_kalshi_event_tail("KXMLBGAME-26JUL171335TBBOSG1")
        assert pair == "TBBOS"
        assert game_num == "1"
        # 13:35 ET on 2026-07-17 is 17:35 UTC.
        assert start.isoformat() == "2026-07-17T17:35:00+00:00"

    def test_plain_tail(self):
        start, pair, game_num = _parse_kalshi_event_tail("KXMLBGAME-26JUL181610TBBOS")
        assert pair == "TBBOS"
        assert game_num is None
        assert start.isoformat() == "2026-07-18T20:10:00+00:00"

    def test_unparseable_tail(self):
        assert _parse_kalshi_event_tail("KXMLB-26-BOS") == (None, None, None)

    def test_time_less_tail(self):
        # Real WNBA tickers omit the HHMM segment (observed live 2026-07-18):
        # the pair must still parse for matching; only start time is lost.
        start, pair, game_num = _parse_kalshi_event_tail("KXWNBAGAME-26JUL17SEAIND")
        assert pair == "SEAIND"
        assert start is None
        assert game_num is None


class TestResolveGameMarketMocked:
    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_settled_market_resolves_for_finished_game(self, mock_summary, mock_kalshi):
        mock_summary.return_value = _mlb_summary("2026-07-17T17:35Z")

        # 'any' searches open, settled, closed; game 1 only exists settled.
        def by_status(series, query, status, limit=200, report=None):
            if status == "open":
                return [
                    _winner_market("26JUL171910TBBOSG2", "TB", 16),
                    _winner_market("26JUL171910TBBOSG2", "BOS", 83),
                ]
            if status == "settled":
                return [
                    _winner_market("26JUL171335TBBOSG1", "TB", 0, "finalized", last_price=1),
                    _winner_market("26JUL171335TBBOSG1", "BOS", 0, "finalized", last_price=99),
                ]
            return []

        mock_kalshi.side_effect = by_status

        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        data = result["data"]
        # Game 1's settled market wins on start time, not game 2's open one.
        assert data["kalshi_ticker"] == "KXMLBGAME-26JUL171335TBBOSG1-BOS"
        assert data["market_status"] == "finalized"
        assert data["home_yes_cents"] == 99.0
        assert data["market_start"] == "2026-07-17T17:35:00Z"
        assert data["teams"]["home"]["location"] == "Boston"

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_no_match_errors(self, mock_summary, mock_kalshi):
        mock_summary.return_value = _mlb_summary()
        mock_kalshi.return_value = []
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is False

    def test_bad_status_param(self):
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "1", "status": "weird"}})
        assert result["status"] is False

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_rejects_market_from_a_different_date(self, mock_summary, mock_kalshi):
        # Observed live: asking for a FINISHED game returned the same teams'
        # NEXT game (the only market still open), fusing that price with this
        # game's ESPN frame. A lone far-off candidate must be rejected, not
        # accepted for lack of competition.
        mock_summary.return_value = _mlb_summary("2026-07-24T23:15Z")
        mock_kalshi.side_effect = lambda series, query, status, limit=200, report=None: (
            [
                _winner_market("26JUL251610TORBOS", "TOR", 50),
                _winner_market("26JUL251610TORBOS", "BOS", 50),
            ]
            if status == "open"
            else []
        )
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is False, "next day's market must not resolve for this game"

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_accepts_same_day_market_despite_start_drift(self, mock_summary, mock_kalshi):
        # A few hours of same-day drift (delay, ESPN/Kalshi disagreeing on the
        # scheduled time) must still resolve.
        mock_summary.return_value = _mlb_summary("2026-07-17T17:35Z")
        mock_kalshi.side_effect = lambda series, query, status, limit=200, report=None: (
            [
                _winner_market("26JUL171910TBBOS", "TB", 37),
                _winner_market("26JUL171910TBBOS", "BOS", 63),
            ]
            if status == "open"
            else []
        )
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        assert result["data"]["home_yes_cents"] == 63.0

    @pytest.mark.parametrize(
        "tail, resolves",
        [
            ("26JUL171910TBBOSG2", False),  # the other game of the day, within the 12-hour drift
            ("26JUL17TBBOSG1", False),  # a game number with no time proves nothing
            ("26JUL171335TBBOSG1", True),  # this game's own start
            ("26JUL171910TBBOS", True),  # no game number: same-day drift still resolves
        ],
    )
    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_a_lone_doubleheader_game_needs_this_games_start(self, mock_summary, mock_kalshi, tail, resolves):
        # The board's rule (test_lone_doubleheader_contract_needs_exact_time), on the resolver.
        mock_summary.return_value = _mlb_summary("2026-07-17T17:35Z")
        mock_kalshi.side_effect = lambda series, query, status, limit=200, report=None: (
            [_winner_market(tail, "TB", 37), _winner_market(tail, "BOS", 63)] if status == "open" else []
        )
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is resolves

    @pytest.mark.parametrize("start", [None, "bad"])
    @pytest.mark.parametrize(
        "tail, resolves",
        [
            ("26JUL171335TBBOSG1", False),
            ("26JUL171335TBBOSG2", False),
            ("26JUL17TBBOSG2", False),
            ("26JUL17TBBOS", True),  # no game number: resolves as before
        ],
    )
    @pytest.mark.parametrize("command", [resolve_game_market, get_live_tick])
    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_without_a_start_no_doubleheader_game_is_proven(
        self, mock_summary, mock_kalshi, command, tail, resolves, start
    ):
        mock_summary.return_value = _mlb_summary(start)
        mock_kalshi.return_value = [_winner_market(tail, "BOS", 63), _winner_market(tail, "TB", 37)]
        assert command({"params": {"sport": "mlb", "event_id": "123"}})["status"] is resolves

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_time_less_ticker_survives_the_date_guard(self, mock_summary, mock_kalshi):
        # A tail with no embedded time can't be date-checked; it must NOT be
        # dropped by the guard, or time-less series (real WNBA tickers) would
        # stop resolving entirely.
        mock_summary.return_value = _mlb_summary("2026-07-17T17:35Z")
        mock_kalshi.side_effect = lambda series, query, status, limit=200, report=None: (
            [
                _winner_market("26JUL17TBBOS", "TB", 37),
                _winner_market("26JUL17TBBOS", "BOS", 63),
            ]
            if status == "open"
            else []
        )
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        assert result["data"]["home_yes_cents"] == 63.0

    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_one_cent_price_not_rescaled(self, mock_summary, mock_kalshi):
        # A genuine 1c (1% win-prob) home price must stay 1c, not be mistaken
        # for a 0-1 probability and rescaled to 100c. yes_bid is integer cents.
        mock_summary.return_value = _mlb_summary("2026-07-17T17:35Z")
        mock_kalshi.side_effect = lambda series, query, status, limit=200, report=None: (
            [
                _winner_market("26JUL171335TBBOS", "TB", 99),
                _winner_market("26JUL171335TBBOS", "BOS", 1),
            ]
            if status == "open"
            else []
        )
        result = resolve_game_market({"params": {"sport": "mlb", "event_id": "401872178"}})
        assert result["status"] is True
        assert result["data"]["home_yes_cents"] == 1.0


# ============================================================
# Cross-sport coverage: get_live_tick / resolve_game_market beyond MLB.
#
# Success-path tests previously only exercised sport="mlb"; these extend the
# same fixtures to the other KALSHI_SERIES/_ESPN_SPORT_PATHS entries the
# markets module already registers (nfl covered via the momentum mock demo).
# Team pairs mirror real ticker shapes we've seen live where possible (WNBA
# SEA@IND matches the actual KXWNBAGAME-26JUL17SEAIND-IND ticker observed
# 2026-07-18).
# ============================================================

CROSS_SPORT_GAMES = [
    pytest.param(
        "nba",
        "KXNBAGAME",
        "BOS",
        "Boston Celtics",
        "Boston",
        "MIA",
        "Miami Heat",
        "Miami",
        "MIABOS",
        id="nba",
    ),
    pytest.param(
        "nhl",
        "KXNHLGAME",
        "TOR",
        "Toronto Maple Leafs",
        "Toronto",
        "BOS",
        "Boston Bruins",
        "Boston",
        "BOSTOR",
        id="nhl",
    ),
    pytest.param(
        "wnba",
        "KXWNBAGAME",
        "IND",
        "Indiana Fever",
        "Indiana",
        "SEA",
        "Seattle Storm",
        "Seattle",
        "SEAIND",
        id="wnba",
    ),
    pytest.param(
        "cfb",
        "KXNCAAFGAME",
        "OSU",
        "Ohio State Buckeyes",
        "Ohio State",
        "MICH",
        "Michigan Wolverines",
        "Michigan",
        "MICHOSU",
        id="cfb",
    ),
    pytest.param(
        "cbb",
        "KXNCAAMBGAME",
        "DUKE",
        "Duke Blue Devils",
        "Duke",
        "UNC",
        "North Carolina Tar Heels",
        "North Carolina",
        "UNCDUKE",
        id="cbb",
    ),
]


def _college_event(series, event_tail, sides, game):
    """A college game's Kalshi event as the series read returns it: each contract names its team."""
    return {
        "event_ticker": f"{series}-{event_tail}",
        "title": game,
        "markets": [
            {**market, "title": f"{name} wins", "yes_sub_title": name, "event_title": game}
            for market, name in sides
        ],
    }


def _college_reads(sport, series, event_tail, away, home, game, by_status):
    """Patches for a college game: ESPN's day has no other game, Kalshi's series lists ``by_status``."""
    if sport not in ("cbb", "cfb"):
        return []

    def series_events(_sport, statuses=("open",)):
        return [
            _college_event(series, event_tail, list(zip(by_status(series, "", status), (away, home))), game)
            for status in statuses
            if by_status(series, "", status)
        ], ""

    return [
        patch("sports_skills.markets._connector._kalshi_series_events", side_effect=series_events),
        patch("sports_skills.markets._connector._fetch_schedule", return_value=[]),
    ]


class TestGetLiveTickCrossSport:
    @pytest.mark.parametrize(
        "sport,series,home_abbr,home_name,home_loc,away_abbr,away_name,away_loc,pair",
        CROSS_SPORT_GAMES,
    )
    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_shape_conversion_per_sport(
        self,
        mock_summary,
        mock_kalshi,
        sport,
        series,
        home_abbr,
        home_name,
        home_loc,
        away_abbr,
        away_name,
        away_loc,
        pair,
    ):
        mock_summary.return_value = _game_summary(home_abbr, home_name, home_loc, away_abbr, away_name, away_loc)
        event_tail = f"26JUL171335{pair}"
        mock_kalshi.return_value = [
            _winner_market(event_tail, away_abbr, 37, series=series),
            _winner_market(event_tail, home_abbr, 63, series=series),
        ]
        game = f"{away_loc} vs {home_loc}"
        college = _college_reads(
            sport, series, event_tail, away_loc, home_loc, game, lambda *a: mock_kalshi.return_value if a[2] == "open" else []
        )

        with ExitStack() as stack:
            reads = [stack.enter_context(each) for each in college]
            result = get_live_tick({"params": {"sport": sport, "event_id": "999"}})
        assert result["status"] is True
        data = result["data"]
        assert data["sport"] == sport
        assert data["teams"]["home"]["abbrev"] == home_abbr
        assert data["teams"]["away"]["abbrev"] == away_abbr
        assert data["home_price_cents"] == 63.0
        assert data["kalshi_ticker"] == f"{series}-{event_tail}-{home_abbr}"

        # The sport's own game-market series was searched (KALSHI_SERIES[sport] + "GAME"):
        # by the home location, or in full for a college game, whose listings are judged for the whole day.
        if reads:
            assert reads[0].call_args[0][0] == sport and not mock_kalshi.called
            return
        searched_series, query, status = mock_kalshi.call_args[0][:3]
        assert searched_series == series
        assert query == home_loc.lower()
        assert status == "open"


def test_a_non_college_listing_is_still_taken_by_its_title():
    """Outside college the resolver keeps reading a title naming both locations, whatever the ticker's codes."""
    from datetime import datetime, timezone

    from sports_skills.markets._connector import _resolve_kalshi_game_market

    listing = [
        {**_winner_market("26DEC22MIABOS", side, bid, series="KXNBAGAME"), "event_title": "Miami vs Boston"}
        for side, bid in (("MIA", 32), ("BOS", 68))
    ]
    # No club of the league is coded MIA here, so the title is what places the listing.
    league = [{"id": "2", "abbreviation": "BOS"}, {"id": "14", "abbreviation": "XYZ"}]
    with (
        patch("sports_skills.markets._connector._kalshi_game_search", return_value=listing),
        patch("sports_skills.markets._connector._league_teams", return_value=league),
    ):
        market = _resolve_kalshi_game_market(
            "nba",
            {"abbrev": "BOS", "location": "Boston"},
            {"abbrev": "XYZ", "location": "Miami"},
            datetime(2026, 12, 23, 1, tzinfo=timezone.utc),
        )
    assert market["ticker"] == "KXNBAGAME-26DEC22MIABOS-BOS"
    assert market["yes_cents"] == 68.0


@pytest.mark.parametrize(
    "away,home,day,title,ticker",
    [
        (("GS", "Golden State"), ("LAC", "LA"), 23, "Golden State vs Los Angeles C", "GSWLAC-LAC"),
        (("LAC", "LA"), ("GS", "Golden State"), 23, "Los Angeles C vs Golden State", "LACGSW-GSW"),
        (("DEN", "Denver"), ("LAC", "LA"), 21, "Denver vs Los Angeles C", "DENLAC-LAC"),
    ],
)
def test_the_clippers_are_found_though_espn_puts_them_in_la(away, home, day, title, ticker):
    """ESPN's location for the Clippers is "LA", which no Kalshi title says; ESPN and Kalshi also code teams apart."""
    from datetime import datetime, timezone

    from sports_skills.markets._connector import _resolve_kalshi_game_market

    pair, home_code = ticker.split("-")
    sides = (pair[: -len(home_code)], home_code)
    listing = [
        {**_winner_market(f"26DEC{day}{pair}", side, 50, series="KXNBAGAME"), "event_title": title} for side in sides
    ]

    def search(series, query, status, **_):
        return [m for m in listing if query in m["event_title"].lower().split(" vs ")[1]]

    with patch("sports_skills.markets._connector._kalshi_game_search", side_effect=search):
        market = _resolve_kalshi_game_market(
            "nba",
            {"abbrev": home[0], "location": home[1]},
            {"abbrev": away[0], "location": away[1]},
            datetime(2026, 12, day + 1, 3, 30, tzinfo=timezone.utc),
        )
    assert market and market["ticker"] == f"KXNBAGAME-26DEC{day}{ticker}"


def _listed(sport, *events):
    """A Kalshi game search, by status: each event is (tail of two three-letter codes, title, status)."""
    series = f"KX{sport.upper()}GAME"
    rows = [
        {**_winner_market(tail, code, 50, status=status, series=series), "event_title": title}
        for tail, title, status in events
        for code in (tail[-6:-3], tail[-3:])
    ]

    def search(_series, _query, status, **_):
        wanted = {"open": ("active",), "settled": ("finalized", "settled"), "closed": ("closed",)}[status]
        return [row for row in rows if row["status"] in wanted]

    return search


# Recorded from Kalshi and ESPN, December 2026: (sport, away, home, ESPN start, listings, the game's market).
_CITY_GAMES = [
    # A late tip in Los Angeles is the day before in UTC; the Lakers host Memphis the next day.
    (
        "nba", ("MEM", "Memphis"), ("LAC", "LA"), (2026, 12, 27, 3, 30),
        [("26DEC27MEMLAL", "Memphis vs Los Angeles L", "active"), ("26DEC26MEMLAC", "Memphis vs Los Angeles C", "finalized")],
        "KXNBAGAME-26DEC26MEMLAC-LAC",
    ),
    (
        "nba", ("PHI", "Philadelphia"), ("LAL", "Los Angeles"), (2026, 12, 25, 22, 0),
        [("26DEC27PHILAC", "Philadelphia vs Los Angeles C", "active"), ("26DEC25PHILAL", "Philadelphia vs Los Angeles L", "finalized")],
        "KXNBAGAME-26DEC25PHILAL-LAL",
    ),
    # Both clubs of one city, and one of them the next week against another club.
    (
        "nhl", ("NYR", "New York"), ("NYI", "New York"), (2026, 12, 21, 0, 0),
        [("26DEC27NYRSTL", "New York R vs St. Louis", "finalized"), ("26DEC20NYRNYI", "New York R vs New York I", "finalized")],
        "KXNHLGAME-26DEC20NYRNYI-NYI",
    ),
    # The same two teams the next night.
    (
        "nhl", ("DAL", "Dallas"), ("WPG", "Winnipeg"), (2026, 12, 20, 0, 0),
        [("26DEC20DALWPG", "Dallas vs Winnipeg", "finalized"), ("26DEC19DALWPG", "Dallas vs Winnipeg", "finalized")],
        "KXNHLGAME-26DEC19DALWPG-WPG",
    ),
    # The return game a week later, sides swapped.
    (
        "nba", ("CHA", "Charlotte"), ("ORL", "Orlando"), (2026, 12, 24, 0, 0),
        [("26DEC29ORLCHA", "Orlando vs Charlotte", "active"), ("26DEC23CHAORL", "Charlotte vs Orlando", "finalized")],
        "KXNBAGAME-26DEC23CHAORL-ORL",
    ),
    # Right before the fix, and still right: the game's own day beside another of the city's games.
    (
        "nba", ("GS", "Golden State"), ("LAC", "LA"), (2026, 12, 24, 3, 30),
        [("26DEC23GSWLAC", "Golden State vs Los Angeles C", "finalized"), ("26DEC29GSWLAL", "Golden State vs Los Angeles L", "finalized")],
        "KXNBAGAME-26DEC23GSWLAC-LAC",
    ),
    (
        "nba", ("PHI", "Philadelphia"), ("LAC", "LA"), (2026, 12, 28, 2, 0),
        [("26DEC27PHILAC", "Philadelphia vs Los Angeles C", "active"), ("26DEC25PHILAL", "Philadelphia vs Los Angeles L", "finalized")],
        "KXNBAGAME-26DEC27PHILAC-LAC",
    ),
    (
        "nba", ("LAC", "LA"), ("MIA", "Miami"), (2026, 12, 19, 1, 0),
        [("26DEC18LACMIA", "Los Angeles C vs Miami", "finalized"), ("26DEC21CHIMIA", "Chicago vs Miami", "finalized")],
        "KXNBAGAME-26DEC18LACMIA-MIA",
    ),
]  # fmt: skip


@pytest.mark.parametrize("sport,away,home,start,listings,ticker", _CITY_GAMES)
def test_a_game_gets_the_market_of_its_own_two_teams_and_day(sport, away, home, start, listings, ticker):
    """Another game of a club of the same city, or of the same teams on another day, is not this game."""
    from datetime import datetime, timezone

    from sports_skills.markets._connector import _resolve_kalshi_game_market

    with (
        patch("sports_skills.markets._connector._kalshi_game_search", side_effect=_listed(sport, *listings)),
        patch("sports_skills.markets._connector._league_teams", return_value=[]),
    ):
        market = _resolve_kalshi_game_market(
            sport,
            {"abbrev": home[0], "location": home[1]},
            {"abbrev": away[0], "location": away[1]},
            datetime(*start, tzinfo=timezone.utc),
            ("open", "settled", "closed"),
        )
    assert market and market["ticker"] == ticker


@pytest.mark.parametrize("sport,away,home,start,listings,ticker", _CITY_GAMES[:5])
def test_a_game_whose_own_market_is_not_listed_has_none(sport, away, home, start, listings, ticker):
    """Kalshi no longer lists some games; the listing left is another game's and is never taken for it."""
    from datetime import datetime, timezone

    from sports_skills.markets._connector import _resolve_kalshi_game_market

    others = [listing for listing in listings if not ticker.startswith(f"KX{sport.upper()}GAME-{listing[0]}-")]
    league = [{"id": str(n), "abbreviation": code} for n, code in enumerate(("LAL", "LAC", "NYR", "NYI", "STL", "MEM", "PHI"))]
    with (
        patch("sports_skills.markets._connector._kalshi_game_search", side_effect=_listed(sport, *others)),
        patch("sports_skills.markets._connector._league_teams", return_value=league),
    ):
        market = _resolve_kalshi_game_market(
            sport,
            {"abbrev": home[0], "location": home[1]},
            {"abbrev": away[0], "location": away[1]},
            datetime(*start, tzinfo=timezone.utc),
            ("open", "settled", "closed"),
        )
    assert market is None


def test_a_title_stands_in_only_for_a_code_no_other_club_has():
    """ESPN's CHW is Kalshi's CWS: the title places the listing. A title of two places whose
    listing is coded as another club of the league (LAC for the Lakers' game) never does."""
    from datetime import datetime, timezone

    from sports_skills.markets._connector import _resolve_kalshi_game_market

    league = [{"id": str(n), "abbreviation": code} for n, code in enumerate(("CHW", "BOS", "CHC", "LAL", "LAC", "PHI"))]
    sox = _listed("mlb", ("26JUL17CWSBOS", "Chicago WS vs Boston", "active"))
    philly = _listed("nba", ("26DEC25PHILAC", "Philadelphia vs Los Angeles C", "active"))
    with patch("sports_skills.markets._connector._league_teams", return_value=league):
        with patch("sports_skills.markets._connector._kalshi_game_search", side_effect=sox):
            market = _resolve_kalshi_game_market(
                "mlb", {"abbrev": "BOS", "location": "Boston"}, {"abbrev": "CHW", "location": "Chicago"},
                datetime(2026, 7, 17, 23, 10, tzinfo=timezone.utc),
            )  # fmt: skip
        assert market and market["ticker"] == "KXMLBGAME-26JUL17CWSBOS-BOS"
        with patch("sports_skills.markets._connector._kalshi_game_search", side_effect=philly):
            market = _resolve_kalshi_game_market(
                "nba", {"abbrev": "LAL", "location": "Los Angeles"}, {"abbrev": "PHI", "location": "Philadelphia"},
                datetime(2026, 12, 25, 22, tzinfo=timezone.utc),
            )  # fmt: skip
        assert market is None


class TestResolveGameMarketCrossSport:
    @pytest.mark.parametrize(
        "sport,series,home_abbr,home_name,home_loc,away_abbr,away_name,away_loc,pair",
        CROSS_SPORT_GAMES,
    )
    @patch("sports_skills.markets._connector._kalshi_game_search")
    @patch("sports_skills._espn_base.espn_summary")
    def test_settled_market_resolves_per_sport(
        self,
        mock_summary,
        mock_kalshi,
        sport,
        series,
        home_abbr,
        home_name,
        home_loc,
        away_abbr,
        away_name,
        away_loc,
        pair,
    ):
        mock_summary.return_value = _game_summary(
            home_abbr,
            home_name,
            home_loc,
            away_abbr,
            away_name,
            away_loc,
            short_detail="Final",
        )
        event_tail = f"26JUL171335{pair}"

        def by_status(series_arg, query, status, limit=200, report=None):
            if status == "settled":
                return [
                    _winner_market(event_tail, away_abbr, 0, "finalized", last_price=1, series=series),
                    _winner_market(event_tail, home_abbr, 0, "finalized", last_price=99, series=series),
                ]
            return []

        mock_kalshi.side_effect = by_status
        college = _college_reads(sport, series, event_tail, away_loc, home_loc, f"{away_loc} vs {home_loc}", by_status)

        with ExitStack() as stack:
            for each in college:
                stack.enter_context(each)
            result = resolve_game_market({"params": {"sport": sport, "event_id": "999"}})
        assert result["status"] is True
        data = result["data"]
        assert data["kalshi_ticker"] == f"{series}-{event_tail}-{home_abbr}"
        assert data["market_status"] == "finalized"
        assert data["home_yes_cents"] == 99.0
        assert data["teams"]["home"]["location"] == home_loc


# ============================================================
# Momentum primitives: mock tick + timestamp-scoped plays
# ============================================================


def _mock_game_file(tmp_path):
    """A minimal mock game JSON matching the demo fixture's shape."""
    import json

    game = {
        "game_id": "mock-mlb-tb-bos-2026",
        "sport": "mlb",
        "teams": {
            "home": {"abbrev": "BOS", "name": "Boston Red Sox"},
            "away": {"abbrev": "TB", "name": "Tampa Bay Rays"},
        },
        "timeline": [
            {
                "timestamp": "2026-07-17T18:00:00Z",
                "game_clock": "Bot 1st",
                "polymarket_home_price_cents": 55,
                "play_by_play": [
                    {
                        "id": "p1",
                        "sequenceNumber": "1",
                        "wallclock": "2026-07-17T17:59:10Z",
                        "text": "Durbin walked.",
                        "type": {"text": "Walk"},
                        "period": {"displayValue": "1st Inning"},
                        "clock": {"displayValue": ""},
                        "homeScore": 0,
                        "awayScore": 0,
                        "scoringPlay": False,
                        "team": {"id": "2"},
                    }
                ],
            },
            {
                "timestamp": "2026-07-17T18:03:00Z",
                "game_clock": "Bot 1st",
                "polymarket_home_price_cents": 71,
                "play_by_play": [
                    {
                        "id": "p1",
                        "sequenceNumber": "1",
                        "wallclock": "2026-07-17T17:59:10Z",
                        "text": "Durbin walked.",
                        "type": {"text": "Walk"},
                        "period": {"displayValue": "1st Inning"},
                        "clock": {"displayValue": ""},
                        "homeScore": 0,
                        "awayScore": 0,
                        "scoringPlay": False,
                        "team": {"id": "2"},
                    },
                    {
                        "id": "p2",
                        "sequenceNumber": "2",
                        "wallclock": "2026-07-17T18:02:43Z",
                        "text": "Narváez singled to center, Yoshida scored.",
                        "type": {"text": "Single"},
                        "period": {"displayValue": "1st Inning"},
                        "clock": {"displayValue": ""},
                        "homeScore": 2,
                        "awayScore": 0,
                        "scoringPlay": True,
                        "team": {"id": "2"},
                    },
                ],
            },
        ],
    }
    path = tmp_path / "mock_game.json"
    path.write_text(json.dumps(game), encoding="utf-8")
    return str(path)


class TestGetMockTick:
    def test_returns_a_timeline_tick(self, tmp_path):
        path = _mock_game_file(tmp_path)
        result = get_mock_tick({"params": {"mock_file_path": path, "interval_seconds": 5}})
        assert result["status"] is True
        data = result["data"]
        assert data["game_id"] == "mock-mlb-tb-bos-2026"
        assert data["total_ticks"] == 2
        assert data["tick_index"] in (0, 1)
        assert data["polymarket_home_price_cents"] in (55, 71)

    def test_missing_file_errors(self):
        result = get_mock_tick({"params": {"mock_file_path": "/nope/missing.json"}})
        assert result["status"] is False


class TestGetPlaysNearTimestampMock:
    """The mock branch: `mock_file_path` selects the plays embedded in the mock
    file's timeline — no network, and the same output shape as the live branch."""

    def test_window_filters_embedded_plays(self, tmp_path):
        path = _mock_game_file(tmp_path)
        result = get_plays_near_timestamp(
            {
                "params": {
                    "sport": "mlb",
                    "mock_file_path": path,
                    "timestamp": "2026-07-17T18:03:00Z",
                    "window_seconds": 60,
                }
            }
        )
        assert result["status"] is True
        data = result["data"]
        assert data["source"] == "mock-file"
        # Only the RBI single is inside [18:02:00, 18:03:00]; the walk
        # (17:59:10) is outside, and the duplicated play is deduped by id.
        assert data["count"] == 1
        assert data["plays"][0]["id"] == "p2"
        assert data["plays"][0]["scoring_play"] is True
        # game_id falls back to the mock file's own id.
        assert data["game_id"] == "mock-mlb-tb-bos-2026"

    def test_wider_window_includes_both_plays_sorted(self, tmp_path):
        path = _mock_game_file(tmp_path)
        result = get_plays_near_timestamp(
            {
                "params": {
                    "sport": "mlb",
                    "mock_file_path": path,
                    "timestamp": "2026-07-17T18:03:00Z",
                    "window_seconds": 600,
                }
            }
        )
        assert result["status"] is True
        plays = result["data"]["plays"]
        assert [p["id"] for p in plays] == ["p1", "p2"]

    def test_missing_mock_file_errors(self):
        result = get_plays_near_timestamp(
            {
                "params": {
                    "sport": "mlb",
                    "mock_file_path": "/nope/missing.json",
                    "timestamp": "2026-07-17T18:03:00Z",
                }
            }
        )
        assert result["status"] is False


class TestGetPlaysNearTimestampLive:
    """The live branch: `game_id` fetches the RAW ESPN summary (wallclocks are
    only present there — the shared normalizer strips them)."""

    def _raw_summary(self):
        return {
            "plays": [
                {
                    "id": "401872178001",
                    "sequenceNumber": "1",
                    "wallclock": "2026-07-17T18:00:21Z",
                    "text": "Duran hit sacrifice fly to center, Durbin scored.",
                    "type": {"text": "Sac Fly"},
                    "period": {"displayValue": "1st Inning"},
                    "clock": {"displayValue": ""},
                    "homeScore": 1,
                    "awayScore": 0,
                    "scoringPlay": True,
                    "team": {"id": "2"},
                },
                {
                    "id": "401872178002",
                    "sequenceNumber": "2",
                    "wallclock": "2026-07-17T18:30:00Z",
                    "text": "Later play, outside the window.",
                    "type": {"text": "Groundout"},
                    "period": {"displayValue": "2nd Inning"},
                    "clock": {"displayValue": ""},
                    "homeScore": 3,
                    "awayScore": 0,
                    "scoringPlay": False,
                    "team": {"id": "2"},
                },
                {
                    "id": "401872178003",
                    "sequenceNumber": "3",
                    # No wallclock — must be skipped, not crash.
                    "text": "Broadcast note.",
                },
            ]
        }

    @patch("sports_skills._espn_base.espn_summary")
    def test_window_filters_raw_espn_plays(self, mock_summary):
        mock_summary.return_value = self._raw_summary()
        result = get_plays_near_timestamp(
            {
                "params": {
                    "sport": "mlb",
                    "game_id": "401872178",
                    "timestamp": "2026-07-17T18:01:00Z",
                    "window_seconds": 120,
                }
            }
        )
        assert result["status"] is True
        data = result["data"]
        assert data["source"] == "espn-live"
        assert data["count"] == 1
        assert data["plays"][0]["id"] == "401872178001"
        assert data["plays"][0]["scoring_play"] is True
        assert data["plays_without_wallclock"] == 1
        # The raw summary path was used (sport path + event id).
        mock_summary.assert_called_once_with("baseball/mlb", "401872178")

    def test_live_branch_requires_game_id(self):
        result = get_plays_near_timestamp({"params": {"sport": "mlb", "timestamp": "2026-07-17T18:01:00Z"}})
        assert result["status"] is False


# ============================================================
# Kalshi game matching: location titles and team codes
# ============================================================


def _identity(away_abbr, home_abbr, day):
    return {
        "away": {"name": "Away Team", "abbreviation": away_abbr, "nickname": "Team"},
        "home": {"name": "Home Team", "abbreviation": home_abbr, "nickname": "Team"},
        "start_utc": None,
        "dates": {day},
    }


class TestKalshiTeamCodes:
    """Kalshi abbreviates some teams differently from ESPN (NYK vs NY)."""

    @pytest.mark.parametrize(
        ("sport", "ticker", "away", "home", "side"),
        [
            ("nba", "KXNBAGAME-26NOV17NYKTOR-NYK", "NY", "TOR", "away"),
            ("nba", "KXNBAGAME-26NOV17DETSAS-SAS", "DET", "SA", "home"),
            ("nba", "KXNBAGAME-26NOV17UTALAC-UTA", "UTAH", "LAC", "away"),
            ("nba", "KXNBAGAME-26NOV17GSWDAL-GSW", "GS", "DAL", "away"),
            ("nba", "KXNBAGAME-26NOV17WASTOR-WAS", "WSH", "TOR", "away"),
            ("nba", "KXNBAGAME-26NOV17NOPHOU-NOP", "NO", "HOU", "away"),
            ("nfl", "KXNFLGAME-26NOV17JACNYG-JAC", "JAX", "NYG", "away"),
            ("nfl", "KXNFLGAME-26NOV17CINWAS-WAS", "CIN", "WSH", "home"),
            ("nhl", "KXNHLGAME-26NOV17COLUTA-UTA", "COL", "UTAH", "home"),
        ],
    )
    def test_espn_codes_match_kalshi_tickers(self, sport, ticker, away, home, side):
        assert _kalshi_ticker_identity(ticker, sport, _identity(away, home, "2026-11-17"), side) == ""

    def test_other_side_is_still_refused(self):
        identity = _identity("NY", "TOR", "2026-11-17")
        assert _kalshi_ticker_identity("KXNBAGAME-26NOV17NYKTOR-TOR", "nba", identity, "away") != ""


def _kalshi_event(event_ticker, title, sides):
    return {
        "source": "kalshi",
        "event_ticker": event_ticker,
        "title": title,
        "status": "active",
        "markets": [
            {"ticker": f"{event_ticker}-{code}", "title": f"{title} Winner?", "yes_price": price}
            for code, price in sides.items()
        ],
    }


class TestCompareOddsKalshiByTicker:
    """Kalshi titles games by location ("Miami vs Buffalo"), so a mascot
    query finds nothing; the game is picked from its series by ticker."""

    @staticmethod
    def _compare(search_kalshi):
        mod = MagicMock()
        mod.get_game_summary.return_value = {
            "status": True,
            "data": {
                "game_info": {"start_time": "2026-11-22T18:00Z"},
                "competitors": [
                    {"team": {"name": "Buffalo Bills", "abbreviation": "BUF"}, "home_away": "home"},
                    {"team": {"name": "Miami Dolphins", "abbreviation": "MIA"}, "home_away": "away"},
                ],
                "odds": {},
            },
        }
        with (
            patch("sports_skills.markets._connector._load_sport_module", return_value=mod),
            patch("sports_skills.markets._connector._search_kalshi", side_effect=search_kalshi) as mock_kalshi,
            patch("sports_skills.markets._connector._search_polymarket", return_value=[]),
            patch("sports_skills.markets._connector._search_prophetx", return_value=[]),
            patch("sports_skills.markets._connector._search_novig", return_value=[]),
        ):
            return compare_odds({"params": {"sport": "nfl", "event_id": "401"}}), mock_kalshi

    def test_nfl_game_is_found_in_the_game_series(self):
        series_events = [
            _kalshi_event("KXNFLGAME-26NOV22ARIKC", "Arizona vs Kansas City", {"KC": 70, "ARI": 31}),
            _kalshi_event("KXNFLGAME-26NOV22MIABUF", "Miami vs Buffalo", {"BUF": 74, "MIA": 27}),
        ]

        def search(entity, sport, report=None, series_ticker=None, limit=200):
            if report is not None:
                report["transport"] = "ok"
            return series_events if series_ticker == "KXNFLGAME" else []

        result, _ = self._compare(search)

        data = result["data"]
        assert data["sources"]["kalshi"]["outcome"] == "ok"
        assert [e["event_ticker"] for e in data["kalshi_markets"]] == ["KXNFLGAME-26NOV22MIABUF"]
        home = [(q["venue"], q["contract_id"], q["implied_probability"]) for q in data["side_prices"]["home"]["quotes"]]
        away = [(q["venue"], q["contract_id"], q["implied_probability"]) for q in data["side_prices"]["away"]["quotes"]]
        assert home == [("kalshi", "KXNFLGAME-26NOV22MIABUF-BUF", 0.74)]
        assert away == [("kalshi", "KXNFLGAME-26NOV22MIABUF-MIA", 0.27)]

    def test_falls_back_to_the_text_search(self):
        calls = []

        def search(entity, sport, report=None, series_ticker=None, limit=200):
            calls.append((entity, series_ticker))
            return []

        self._compare(search)

        assert calls == [("", "KXNFLGAME"), ("Dolphins Bills", None)]


# ============================================================
# #280: the dashboard searches each venue the way it can be matched
# ============================================================


def _scheduled_game(sport, away_abbr, away_name, home_abbr, home_name, start_time):
    """A row in the shape `_extract_games` hands `get_todays_markets`."""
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


def _kalshi_game_event(series, tail, sides):
    """A Kalshi game event in the shape `_search_kalshi` returns."""
    return {
        "source": "kalshi",
        "event_ticker": f"{series}-{tail}",
        "title": "Miami vs Philadelphia",
        "status": "active",
        "markets": [{"ticker": f"{series}-{tail}-{side}", "title": "Winner?"} for side in sides],
    }


class TestTodaysMarketsFindsKalshiGames:
    """Kalshi titles games by city ("Miami vs Philadelphia") and Polymarket by
    mascot, so the ESPN display names the dashboard searched with
    ("Miami Heat Philadelphia 76ers") matched neither: on 2026-11-25 it found
    markets for 0 of the 24 NBA, NHL and NFL games on the board.
    """

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_kalshi_is_matched_by_ticker_and_the_rest_by_mascot(
        self, mock_schedules, mock_kalshi, mock_poly, mock_prophetx
    ):
        mock_schedules.return_value = (
            [_scheduled_game("nba", "MIA", "Miami Heat", "PHI", "Philadelphia 76ers", "2026-11-25T22:00Z")],
            [],
        )
        this_game = _kalshi_game_event("KXNBAGAME", "26NOV25MIAPHI", ("MIA", "PHI"))
        another_game = _kalshi_game_event("KXNBAGAME", "26NOV25CHICHA", ("CHI", "CHA"))
        mock_kalshi.return_value = [this_game, another_game]
        mock_poly.return_value = []
        mock_prophetx.return_value = []

        game = get_todays_markets({"params": {"sport": "nba"}})["data"]["games"][0]

        # the sport's game series is read in full, and only this game's event kept
        assert mock_kalshi.call_args.kwargs["series_ticker"] == "KXNBAGAME"
        assert [e["event_ticker"] for e in game["kalshi_markets"]] == ["KXNBAGAME-26NOV25MIAPHI"]
        # the other venues are asked by mascot, which is how they title a game
        assert mock_poly.call_args[0][0] == "Heat 76ers"
        assert mock_prophetx.call_args[0][0] == "Heat 76ers"

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_a_back_to_back_keeps_only_the_night_being_played(
        self, mock_schedules, mock_kalshi, mock_poly, mock_prophetx
    ):
        # Seattle at Edmonton on Nov 27 starts 01:00 UTC on the 28th, so it is
        # dated by both days — and matched the next night's game, teams
        # swapped, as well as its own. Kalshi dates a ticker by the venue day.
        mock_schedules.return_value = (
            [_scheduled_game("nhl", "SEA", "Seattle Kraken", "EDM", "Edmonton Oilers", "2026-11-28T01:00Z")],
            [],
        )
        mock_kalshi.return_value = [
            _kalshi_game_event("KXNHLGAME", "26NOV27SEAEDM", ("SEA", "EDM")),
            _kalshi_game_event("KXNHLGAME", "26NOV28EDMSEA", ("EDM", "SEA")),
        ]
        mock_poly.return_value = []
        mock_prophetx.return_value = []

        game = get_todays_markets({"params": {"sport": "nhl"}})["data"]["games"][0]
        assert [e["event_ticker"] for e in game["kalshi_markets"]] == ["KXNHLGAME-26NOV27SEAEDM"]

    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_without_a_start_time_kalshi_is_searched_by_text_alone(
        self, mock_schedules, mock_kalshi, mock_poly, mock_prophetx
    ):
        # No start time means no date leg, so no ticker can be proven to be
        # this game rather than a rematch. The series is not even read; the
        # dashboard asks by mascot, and the game keeps whatever that finds.
        mock_schedules.return_value = (
            [_scheduled_game("nba", "MIA", "Miami Heat", "PHI", "Philadelphia 76ers", "")],
            [],
        )
        mock_kalshi.return_value = []
        mock_poly.return_value = []
        mock_prophetx.return_value = []

        get_todays_markets({"params": {"sport": "nba"}})
        assert mock_kalshi.call_args[0][0] == "Heat 76ers"
        assert "series_ticker" not in mock_kalshi.call_args.kwargs


class TestVenueSearchesRunSideBySide:
    """Each venue search is network-bound: the five run at once, not one after another."""

    @staticmethod
    def _slow(result, seconds=0.3):
        def search(*_args, **_kwargs):
            import time

            time.sleep(seconds)
            return result

        return search

    def test_search_entity_waits_for_the_slowest_venue_only(self):
        import time

        slow = self._slow
        with (
            patch("sports_skills.markets._connector._search_kalshi", slow([{"source": "kalshi"}])),
            patch("sports_skills.markets._connector._search_polymarket", slow([{"source": "polymarket"}])),
            patch("sports_skills.markets._connector._search_prophetx", slow([])),
            patch("sports_skills.markets._connector._search_novig", slow([])),
            patch("sports_skills.markets._connector._search_gemini", slow([])),
        ):
            started = time.monotonic()
            result = search_entity({"params": {"query": "Lakers", "sport": "nba"}})
            elapsed = time.monotonic() - started
        assert result["status"] is True
        assert result["data"]["kalshi"] == [{"source": "kalshi"}]
        assert result["data"]["polymarket"] == [{"source": "polymarket"}]
        assert result["data"]["total_results"] == 2
        assert elapsed < 1.0, f"venues ran one after another ({elapsed:.2f}s)"

    def test_search_entity_reports_each_failed_venue(self):
        def broken(*_args, **_kwargs):
            raise RuntimeError("down")

        with (
            patch("sports_skills.markets._connector._search_kalshi", broken),
            patch("sports_skills.markets._connector._search_polymarket", return_value=[{"source": "polymarket"}]),
            patch("sports_skills.markets._connector._search_prophetx", broken),
            patch("sports_skills.markets._connector._search_novig", return_value=[]),
            patch("sports_skills.markets._connector._search_gemini", return_value=[]),
        ):
            result = search_entity({"params": {"query": "Lakers"}})
        warnings = result.get("warnings") or result["data"].get("warnings") or []
        text = " ".join(str(w) for w in warnings)
        assert "Kalshi search failed: down" in text
        assert "ProphetX search failed: down" in text
        assert result["data"]["polymarket"] == [{"source": "polymarket"}]
        assert result["data"]["kalshi"] == []

    def test_todays_markets_searches_every_game_at_once_and_keeps_game_order(self):
        import time

        games = [
            {"sport": "nba", "name": f"G{i}", "home": {"name": f"H{i}"}, "away": {"name": f"A{i}"}} for i in range(4)
        ]

        def poly(query, _sport=None, report=None):
            time.sleep(0.3)
            return [{"q": query}]

        slow = self._slow
        with (
            patch("sports_skills.markets._connector._fetch_all_schedules", return_value=(games, [])),
            patch("sports_skills.markets._connector._scheduled_game_identity", return_value=None),
            patch("sports_skills.markets._connector._search_kalshi", slow([])),
            patch("sports_skills.markets._connector._search_polymarket", poly),
            patch("sports_skills.markets._connector._search_prophetx", slow([])),
            patch("sports_skills.markets._connector._search_novig", slow([])),
            patch("sports_skills.markets._connector._search_gemini", slow([])),
        ):
            started = time.monotonic()
            result = get_todays_markets({"params": {"sport": "nba"}})
            elapsed = time.monotonic() - started
        names = [g["name"] for g in result["data"]["games"]]
        assert names == ["G0", "G1", "G2", "G3"]
        assert [g["polymarket_markets"] for g in result["data"]["games"]] == [[{"q": f"A{i} H{i}"}] for i in range(4)]
        assert elapsed < 1.5, f"games were searched one after another ({elapsed:.2f}s)"


def _priced_kalshi_event(series, tail, prices):
    event = _kalshi_game_event(series, tail, tuple(prices))
    for market in event["markets"]:
        market["yes_price"] = prices[market["ticker"].rsplit("-", 1)[1]]
    return event


class TestTodaysMarketsMoneylineBoard:
    """A "closest odds tonight" question took one compare_odds per game (18 tool calls).
    The dashboard already holds each game's Kalshi winner markets, so it ranks
    the games itself."""

    @staticmethod
    def dashboard(games, markets, view="board"):
        with (
            patch("sports_skills.markets._connector._fetch_all_schedules", return_value=(games, [])),
            patch("sports_skills.markets._connector._search_kalshi", return_value=markets),
            patch("sports_skills.markets._connector._search_polymarket", return_value=[]),
            patch("sports_skills.markets._connector._search_prophetx", return_value=[]),
        ):
            return get_todays_markets({"params": {"sport": games[0]["sport"], "view": view}})["data"]

    @pytest.mark.parametrize("view", ["board", "full"])
    @pytest.mark.parametrize("tail", ["26NOV28EDMSEA", "26NOV28SEAEDM", "26NOV27EDMSEA", "26NOV272200SEAEDM"])
    def test_lone_rematch_cannot_inherit_tonights_start(self, tail, view):
        game = _scheduled_game("nhl", "SEA", "Seattle Kraken", "EDM", "Edmonton Oilers", "2026-11-28T01:00Z")
        event = _priced_kalshi_event("KXNHLGAME", tail, {"SEA": 59, "EDM": 40})
        data = self.dashboard([game], [event], view)
        assert data["moneyline_board"] == []
        assert "kalshi_moneyline" not in data["games"][0]
        assert not data["games"][0].get("kalshi_markets")

    @pytest.mark.parametrize("tail", ["26JUL17TBBOSG1", "26JUL17TBBOS", "26JUL172500TBBOS", "26JUL171910TBBOSG2"])
    def test_lone_doubleheader_contract_needs_exact_time(self, tail):
        game = _scheduled_game("mlb", "TB", "Rays", "BOS", "Red Sox", "2026-07-17T17:35Z")
        event = _priced_kalshi_event("KXMLBGAME", tail, {"TB": 50, "BOS": 48})
        assert not self.dashboard([game], [event])["moneyline_board"]

    def test_a_numbered_contract_without_a_time_is_not_this_nba_game(self):
        # NBA, no repeat on the slate: only the game-number rule refuses an untimed G1.
        game = _scheduled_game("nba", "DAL", "Mavericks", "DEN", "Nuggets", "2026-07-17T17:35Z")
        numbered = _priced_kalshi_event("KXNBAGAME", "26JUL17DALDENG1", {"DAL": 50, "DEN": 48})
        plain = _priced_kalshi_event("KXNBAGAME", "26JUL17DALDEN", {"DAL": 50, "DEN": 48})
        assert not self.dashboard([game], [numbered])["moneyline_board"]
        assert self.dashboard([game], [plain])["moneyline_board"]

    def test_doubleheader_keeps_each_matching_start_only(self):
        first = _scheduled_game("mlb", "TB", "Rays", "BOS", "Red Sox", "2026-07-17T17:35Z")
        second = {**first, "start_time": "2026-07-17T19:10:00-04:00", "event_id": "2"}
        early = _priced_kalshi_event("KXMLBGAME", "26JUL171335TBBOSG1", {"TB": 50, "BOS": 48})
        late = _priced_kalshi_event("KXMLBGAME", "26JUL171910TBBOSG2", {"TB": 30, "BOS": 68})
        games = self.dashboard([first, second], [late, early])["games"]
        assert [g["kalshi_markets"] for g in games] == [[early], [late]]

    def test_repeated_fixture_requires_unique_start_and_both_contracts_on_one_event(self):
        first = _scheduled_game("nba", "GS", "Warriors", "NY", "Knicks", "2026-11-25T22:00Z")
        second = {**first, "start_time": "2026-11-25T23:00Z", "event_id": "2"}
        untimed = _priced_kalshi_event("KXNBAGAME", "26NOV25GSWNYK", {"GSW": 30, "NYK": 71})
        timed = _priced_kalshi_event("KXNBAGAME", "26NOV251700GSWNYK", {"GSW": 31, "NYK": 70})
        assert not self.dashboard([first, second], [untimed])["moneyline_board"]
        assert not self.dashboard([first, {**first, "event_id": "2"}], [timed])["moneyline_board"]
        assert self.dashboard([first], [untimed])["games"][0]["kalshi_markets"] == [untimed]
        untimed["markets"].pop()
        timed["markets"].pop(0)
        assert not self.dashboard([first], [untimed, timed])["moneyline_board"]

    @pytest.mark.parametrize("unmapped", [False, True])
    def test_text_search_listings_are_preserved_but_not_ranked(self, monkeypatch, unmapped):
        if unmapped:
            monkeypatch.delitem(KALSHI_SERIES, "nba")
        game = _scheduled_game("nba", "MIA", "Heat", "PHI", "76ers", "2026-11-25T22:00Z")
        props = [_priced_kalshi_event("KXNBASPREAD", "26NOV25MIAPHI", {"MIA": 47, "PHI": 52})]
        data = self.dashboard([game], props, "full")
        assert data["games"][0]["kalshi_markets"] == props
        assert not data["moneyline_board"]

    @patch("sports_skills.markets._connector._search_gemini", return_value=[])
    @patch("sports_skills.markets._connector._search_novig", return_value=[])
    @patch("sports_skills.markets._connector._search_prophetx", return_value=[])
    @patch("sports_skills.markets._connector._search_polymarket", return_value=[])
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_games_are_ranked_closest_first(self, mock_schedules, mock_kalshi, *_):
        mock_schedules.return_value = (
            [
                _scheduled_game("nba", "MIA", "Miami Heat", "PHI", "Philadelphia 76ers", "2026-11-25T22:00Z"),
                _scheduled_game("nba", "CHI", "Chicago Bulls", "CHA", "Charlotte Hornets", "2026-11-25T23:00Z"),
                _scheduled_game("nba", "BOS", "Boston Celtics", "NY", "New York Knicks", "2026-11-26T00:30Z"),
            ],
            [],
        )
        mock_kalshi.return_value = [
            _priced_kalshi_event("KXNBAGAME", "26NOV25MIAPHI", {"MIA": 30, "PHI": 71}),
            _priced_kalshi_event("KXNBAGAME", "26NOV25CHICHA", {"CHI": 49, "CHA": 52}),
            # half a market: never ranked
            _priced_kalshi_event("KXNBAGAME", "26NOV25BOSNYK", {"BOS": 55}),
        ]

        data = get_todays_markets({"params": {"sport": "nba"}})["data"]
        board = data["moneyline_board"]
        assert [row["name"] for row in board] == [
            "Chicago Bulls at Charlotte Hornets",
            "Miami Heat at Philadelphia 76ers",
        ]
        assert board[0]["home_probability"] == 0.52 and board[0]["away_probability"] == 0.49
        assert board[0]["gap"] == 0.03 and board[1]["gap"] == 0.41
        # "Tonight's best pick" keeps the evening's rows without matching them against the games list.
        assert [row["start_time"] for row in board] == ["2026-11-25T23:00Z", "2026-11-25T22:00Z"]
        # A caller can go from a ranked price to its market without another lookup.
        assert board[1]["home_ticker"] == "KXNBAGAME-26NOV25MIAPHI-PHI"
        assert board[1]["away_ticker"] == "KXNBAGAME-26NOV25MIAPHI-MIA"
        assert data["games"][0]["kalshi_moneyline"]["home"]["ticker"] == "KXNBAGAME-26NOV25MIAPHI-PHI"
        assert "kalshi_moneyline" not in data["games"][2]

    def test_two_markets_for_one_side_are_not_ranked(self):
        identity = _identity("MIA", "PHI", "2026-11-25")
        events = [
            _priced_kalshi_event("KXNBAGAME", "26NOV25MIAPHI", {"MIA": 30, "PHI": 71}),
            {"markets": [{"ticker": "KXNBAGAME-26NOV25PHIMIA-PHI", "yes_price": 60}]},
        ]
        from sports_skills.markets._connector import _kalshi_game_moneyline

        assert _kalshi_game_moneyline(events, "nba", identity) is None
        assert _kalshi_game_moneyline(events[:1], "nba", identity)["gap"] == 0.41


class TestTodaysMarketsBoardView:
    """The full dashboard of an 11-game slate ran to 374 KB, and paging it cost
    an agent 7-16 extra calls. view="board" searches only Kalshi and keeps
    each game to a summary."""

    @patch("sports_skills.markets._connector._search_gemini")
    @patch("sports_skills.markets._connector._search_novig")
    @patch("sports_skills.markets._connector._search_prophetx")
    @patch("sports_skills.markets._connector._search_polymarket")
    @patch("sports_skills.markets._connector._search_kalshi")
    @patch("sports_skills.markets._connector._fetch_all_schedules")
    def test_board_view_is_kalshi_only_and_small(self, mock_schedules, mock_kalshi, *others):
        mock_schedules.return_value = (
            [_scheduled_game("nba", "MIA", "Miami Heat", "PHI", "Philadelphia 76ers", "2026-11-25T22:00Z")],
            [],
        )
        winners = _priced_kalshi_event("KXNBAGAME", "26NOV25MIAPHI", {"MIA": 30, "PHI": 71})
        mock_kalshi.return_value = [
            winners,
            _priced_kalshi_event("KXNBASPREAD", "26NOV25MIAPHI", {"MIA": 48}),
        ]

        data = get_todays_markets({"params": {"sport": "nba", "view": "board"}})["data"]

        for other in others:
            other.assert_not_called()
        game = data["games"][0]
        assert data["view"] == "board"
        assert "polymarket_markets" not in game and "espn_odds" not in game
        assert game["kalshi_markets"] == [winners]
        assert [m["yes_price"] for m in game["kalshi_markets"][0]["markets"]] == [30, 71]
        assert game["kalshi_moneyline"]["gap"] == 0.41
        assert game["home"] == {"name": "Philadelphia 76ers", "abbreviation": "PHI", "score": None}
        assert data["moneyline_board"][0]["home_probability"] == 0.71

    @pytest.mark.parametrize("view", ["board", "full"])
    def test_a_game_kalshi_no_longer_lists_costs_the_board_no_further_reads(self, view):
        # One finished game sent the board through every other NBA list (spreads, props, awards),
        # one after another, for rows it never shows.
        from sports_skills.markets import _connector as markets

        games = [
            _scheduled_game("nba", "MIA", "Miami Heat", "PHI", "Philadelphia 76ers", "2026-11-25T22:00Z"),
            {**_scheduled_game("nba", "BOS", "Boston Celtics", "NYK", "New York Knicks", "2026-11-25T17:00Z"), "status": "closed"},
        ]
        reads = []

        def kalshi(entity, sport, report=None, series_ticker=None, limit=200):
            reads.append(series_ticker)
            return [_priced_kalshi_event("KXNBAGAME", "26NOV25MIAPHI", {"MIA": 30, "PHI": 71})] if series_ticker else []

        with ExitStack() as stack:
            stack.enter_context(patch.object(markets, "_fetch_all_schedules", return_value=(games, [])))
            stack.enter_context(patch.object(markets, "_search_kalshi", kalshi))
            for venue in ("polymarket", "prophetx", "novig", "gemini"):
                stack.enter_context(patch.object(markets, f"_search_{venue}", return_value=[]))
            data = markets.get_todays_markets({"params": {"sport": "nba", "view": view}})["data"]

        assert reads.count("KXNBAGAME") == 2
        # The full dashboard shows every market of a game, so it still looks further.
        assert reads.count(None) == (0 if view == "board" else 1)
        assert [row["home"] for row in data["moneyline_board"]] == ["Philadelphia 76ers"]
        assert len(data["games"]) == 2

    def test_the_board_says_when_the_game_list_could_not_be_read(self):
        from sports_skills.markets import _connector as markets

        games = [_scheduled_game("nba", "MIA", "Miami Heat", "PHI", "Philadelphia 76ers", "2026-11-25T22:00Z")]

        def kalshi(entity, sport, report=None, series_ticker=None, limit=200):
            report.update(transport="error", detail="HTTP 503") if series_ticker else report.update(transport="ok")
            return []

        with (
            patch.object(markets, "_fetch_all_schedules", return_value=(games, [])),
            patch.object(markets, "_search_kalshi", kalshi),
        ):
            data = markets.get_todays_markets({"params": {"sport": "nba", "view": "board"}})["data"]
        assert any("Kalshi search failed" in w and "HTTP 503" in w for w in data["warnings"])

    def test_unknown_view_is_an_error(self):
        result = get_todays_markets({"params": {"sport": "nba", "view": "tiny"}})
        assert result["status"] is False
        assert "board" in result["message"]

    def test_the_tool_schema_offers_the_view(self):
        from sports_skills import cli

        schema = cli._generate_schema("markets")
        tools = schema.get("commands") or schema.get("tools") or schema
        tool = next(t for t in tools if t.get("command") == "get_todays_markets")
        assert "board" in tool["description"]
        assert "slate-wide" in tool["parameters"]["properties"]["view"]["description"]


@pytest.mark.parametrize("venue", ["Kalshi", "Polymarket", "ProphetX"])
def test_search_entity_reports_a_venue_outage_instead_of_finding_nothing(venue):
    from sports_skills.markets import _connector as markets

    def helper(label):
        def search(entity, sport=None, report=None, **kw):
            if report is not None:
                report.update(transport="error", detail="HTTP 503") if label == venue else report.update(transport="ok")
            return []

        return search

    # patch, not monkeypatch: it unwinds inside the autouse Novig/Gemini patches.
    with ExitStack() as stack:
        for label in ("Kalshi", "Polymarket", "ProphetX", "Novig", "Gemini"):
            stack.enter_context(patch.object(markets, f"_search_{label.lower()}", helper(label)))
        result = markets.search_entity({"params": {"query": "Denver", "sport": "nba"}})
    assert result["data"]["total_results"] == 0
    assert result["data"]["warnings"] == [f"{venue} search failed for 'Denver': HTTP 503"]
    assert result["message"].endswith(f"Search failed on {venue}. Results are incomplete.")


@pytest.mark.parametrize(
    "venue, data, expected",
    [
        ("kalshi", {"failed_reasons": ["KXNBAGAME (after its first page) failed: HTTP 503"]}, "KXNBAGAME (after its first page) failed: HTTP 503"),
        ("kalshi", {"truncated_reasons": ["KXNBASPREAD Kalshi repeated a page cursor"]}, "KXNBASPREAD Kalshi repeated a page cursor"),
        ("prophetx", {"warnings": [{"message": "Markets for event 7 unavailable: HTTP 503"}]}, "Markets for event 7 unavailable: HTTP 503"),
    ],
)
def test_search_entity_reports_a_partial_venue_listing(venue, data, expected):
    # The first page answers and a later one fails: the markets found are real, but not all of them.
    from sports_skills import kalshi, prophetx
    from sports_skills.markets import _connector as markets

    found = {"status": True, "message": "", "data": {"markets": [], "count": 0, **data}}
    empty = {"status": True, "message": "", "data": {"markets": [], "count": 0}}
    with (
        patch.object(kalshi, "search_markets", return_value=found if venue == "kalshi" else empty),
        patch.object(prophetx, "search_markets", return_value=found if venue == "prophetx" else empty),
        patch.object(markets, "_search_polymarket", return_value=[]),
    ):
        result = markets.search_entity({"params": {"query": "Luka Doncic", "sport": "nba"}})
    label = {"kalshi": "Kalshi", "prophetx": "ProphetX"}[venue]
    assert result["data"]["warnings"] == [f"{label} partial coverage for 'Luka Doncic': {expected}"]
    assert f"Partial listing from {label}. Results are incomplete." in result["message"]


@pytest.mark.parametrize("down", [("Kalshi", "Polymarket", "ProphetX", "Novig", "Gemini"), ("Kalshi", "Polymarket", "ProphetX", "Novig")])
def test_search_entity_with_every_venue_asked_down_is_an_error(down):
    # Gemini skipped for the sport was not asked; every venue that was asked failed, so nothing was searched.
    from sports_skills.markets import _connector as markets

    def helper(label):
        def search(entity, sport=None, report=None, **kw):
            if report is not None:
                if label in down:
                    report.update(transport="error", detail="HTTP 503")
                else:
                    report.update(transport="skipped", detail="no listings")
            return []

        return search

    with ExitStack() as stack:
        for label in ("Kalshi", "Polymarket", "ProphetX", "Novig", "Gemini"):
            stack.enter_context(patch.object(markets, f"_search_{label.lower()}", helper(label)))
        result = markets.search_entity({"params": {"query": "Denver", "sport": "nba"}})
    assert result["status"] is False
    assert result["message"].startswith("Search failed on every venue tried")
    assert len(result["data"]["warnings"]) == len(down)


def test_search_entity_with_healthy_empty_venues_is_a_silent_zero():
    from sports_skills.markets import _connector as markets

    def search(entity, sport=None, report=None, **kw):
        if report is not None:
            report.update(transport="ok")
        return []

    with ExitStack() as stack:
        for label in ("Kalshi", "Polymarket", "ProphetX", "Novig", "Gemini"):
            stack.enter_context(patch.object(markets, f"_search_{label.lower()}", search))
        result = markets.search_entity({"params": {"query": "Denver", "sport": "nba"}})
    assert result["status"] is True
    assert "warnings" not in result["data"]
    assert result["message"] == (
        "Found 0 market(s) matching 'Denver'. Say that you could not find one, not that there is none."
    )


@pytest.mark.parametrize(
    "sport, expected",
    [("nfl", "Polymarket fetch failed: HTTP 503"), ("football", "Polymarket epl fetch failed: HTTP 503")],
)
def test_get_sport_markets_reports_a_polymarket_outage(sport, expected):
    from sports_skills import kalshi, polymarket
    from sports_skills.markets import _connector as markets

    empty = {"status": True, "message": "", "data": {"markets": []}}
    down = {"status": False, "message": "HTTP 503", "data": None}
    with patch.object(kalshi, "search_markets", return_value=empty), patch.object(polymarket, "search_markets", return_value=down):
        result = markets.get_sport_markets({"params": {"sport": sport}})
    assert result["data"]["warnings"]
    assert all(w.startswith("Polymarket") and w.endswith("HTTP 503") for w in result["data"]["warnings"])
    assert expected in result["data"]["warnings"]


def test_get_sport_markets_with_every_venue_down_is_an_error_and_one_down_says_partial():
    from sports_skills import kalshi, polymarket
    from sports_skills.markets import _connector as markets

    empty = {"status": True, "message": "", "data": {"markets": []}}
    down = {"status": False, "message": "HTTP 503", "data": None}
    with patch.object(kalshi, "search_markets", return_value=down), patch.object(polymarket, "search_markets", return_value=down):
        result = markets.get_sport_markets({"params": {"sport": "nfl"}})
    assert result["status"] is False
    assert result["data"]["warnings"] == ["Kalshi fetch failed: HTTP 503", "Polymarket fetch failed: HTTP 503"]
    with patch.object(kalshi, "search_markets", return_value=empty), patch.object(polymarket, "search_markets", return_value=down):
        result = markets.get_sport_markets({"params": {"sport": "nfl"}})
    assert result["status"] is True
    assert result["message"].endswith("Results are incomplete: 1 of 2 reads failed.")
    with patch.object(kalshi, "search_markets", return_value=empty), patch.object(polymarket, "search_markets", return_value=empty):
        result = markets.get_sport_markets({"params": {"sport": "nfl"}})
    assert result["message"] == "Found 0 Kalshi + 0 Polymarket market(s) for nfl."
    # Football asks every league and a keyword: all down is an outage, one answering is partial.
    with patch.object(kalshi, "search_markets", return_value=down), patch.object(polymarket, "search_markets", return_value=down):
        result = markets.get_sport_markets({"params": {"sport": "football"}})
    assert result["status"] is False
    assert result["message"].startswith("Every market read failed: ")
    with patch.object(kalshi, "search_markets", return_value=empty), patch.object(polymarket, "search_markets", return_value=down):
        result = markets.get_sport_markets({"params": {"sport": "football"}})
    assert result["status"] is True
    assert "Results are incomplete: " in result["message"] and " reads failed." in result["message"]


def test_match_markets_reports_a_prophetx_directory_read_only_in_part():
    # The directory's first page lists only MLB and its second fails: the NFL may be on it.
    from sports_skills.markets import _connector as markets
    from sports_skills.prophetx import _connector as prophetx

    def answer(endpoint, params=None, ttl=60):
        if (params or {}).get("next"):
            return {"error": True, "status_code": 503, "message": "HTTP 503"}
        return {"next": 2, "data": {"tournaments": [{"id": 40, "name": "MLB", "sport": {"id": 1, "name": "Baseball"}}]}}

    warnings = []
    with (
        patch.object(prophetx, "_request", side_effect=answer),
        patch.object(markets, "_list_novig_games", return_value=[]),
        patch.object(markets, "_list_gemini_games", return_value=None),
    ):
        markets._attach_other_venues([], "nfl", warnings)
    assert len(warnings) == 1
    assert warnings[0].startswith("ProphetX listing failed:") and "incomplete" in warnings[0]


def test_the_price_dashboard_reports_a_venue_listing_read_only_in_part():
    from sports_skills.markets import _connector as markets

    from .test_markets_scans import FIXTURE

    def prophetx(query, sport=None, report=None, **kw):
        report.update(transport="ok", warnings=[{"message": "Events for tournament 31 stopped at a failed page"}])
        return []

    with ExitStack() as stack:
        for label in ("kalshi", "polymarket", "novig", "gemini"):
            stack.enter_context(patch.object(markets, f"_search_{label}", return_value=[]))
        stack.enter_context(patch.object(markets, "_search_prophetx", prophetx))
        stack.enter_context(patch.object(markets, "_fetch_all_schedules", return_value=([dict(FIXTURE["game"], sport="nfl")], [])))
        result = markets.get_todays_markets({"params": {"sport": "nfl", "date": "2026-12-13", "view": "full"}})
    assert result["status"] is True
    [warning] = result["data"]["warnings"]
    assert warning.startswith("ProphetX partial coverage for '")
    assert warning.endswith(": Events for tournament 31 stopped at a failed page")
    assert "incomplete" in result["message"]


def test_search_entity_reports_a_partial_polymarket_listing():
    from sports_skills import polymarket
    from sports_skills.markets import _connector as markets

    partial = {"status": True, "message": "", "data": {"markets": [], "warnings": [{"stage": "events", "message": "HTTP 503"}]}}
    with (
        patch.object(polymarket, "search_markets", return_value=partial),
        patch.object(markets, "_search_kalshi", return_value=[]),
        patch.object(markets, "_search_prophetx", return_value=[]),
    ):
        result = markets.search_entity({"params": {"query": "Denver"}})
    assert result["status"] is True
    assert "Polymarket partial coverage for 'Denver': HTTP 503" in result["data"]["warnings"]
    assert "Partial listing from Polymarket" in result["message"]


def test_the_football_roll_up_keeps_a_keyword_search_answered_only_in_part():
    from sports_skills import kalshi, polymarket
    from sports_skills.markets import _connector as markets

    empty = {"status": True, "message": "", "data": {"markets": []}}
    partial = {"status": True, "message": "", "data": {"markets": [], "warnings": [{"stage": "markets", "message": "API error (503): down"}]}}
    with (
        patch.object(kalshi, "search_markets", return_value=empty),
        patch.object(polymarket, "search_markets", side_effect=lambda **kw: partial if kw.get("query") else empty),
    ):
        result = markets.get_sport_markets({"params": {"sport": "football"}})
    assert result["status"] is True
    assert result["data"]["warnings"] == ["Polymarket keyword 'FIFA' read only in part: API error (503): down"]
    assert result["message"].endswith(" reads answered only in part.")


def test_a_polymarket_price_of_another_shape_is_not_a_price():
    from sports_skills.markets import _connector as markets
    from sports_skills.polymarket import _connector as poly

    with patch.object(poly, "_clob_request", return_value={"unexpected": True}):
        result = markets.get_market_price({"params": {"venue": "polymarket", "token_id": "123"}})
    assert result["status"] is False
    assert "did not return" in result["message"]


def test_compare_odds_says_a_venue_listing_read_only_in_part():
    from sports_skills import prophetx
    from sports_skills.markets import _connector as markets

    sport_module = MagicMock()
    sport_module.get_game_summary.return_value = {
        "status": True,
        "data": {
            "game_info": {"start_time": "2026-01-15T00:30Z"},
            "competitors": [
                {"team": {"name": "Boston Celtics"}, "home_away": "home"},
                {"team": {"name": "Los Angeles Lakers"}, "home_away": "away"},
            ],
            "odds": {"home_odds": -150, "away_odds": 130},
        },
    }
    gap = "Events for tournament 31 stopped at a failed page: HTTP 503"
    partial = {"status": True, "message": "", "data": {"events": [], "warnings": [{"stage": "events", "message": gap}]}}
    with ExitStack() as stack:
        for label in ("kalshi", "polymarket", "novig", "gemini"):
            stack.enter_context(patch.object(markets, f"_search_{label}", return_value=[]))
        stack.enter_context(patch.object(markets, "_load_sport_module", return_value=sport_module))
        stack.enter_context(patch.object(prophetx, "search_markets", return_value=partial))
        result = markets.compare_odds({"params": {"sport": "nba", "event_id": "123"}})
    data = result["data"]
    assert result["status"] is True
    assert data["sources"]["prophetx"]["outcome"] == "partial"
    assert data["warnings"] == [f"prophetx listing read only in part: {gap}"]
    assert "The comparison is incomplete" in result["message"]


def _football_reads(kalshi_reply, poly_reply):
    from sports_skills import kalshi, polymarket
    from sports_skills.markets import _connector as markets

    with (
        patch.object(kalshi, "search_markets", side_effect=lambda **kw: kalshi_reply),
        patch.object(polymarket, "search_markets", side_effect=lambda **kw: poly_reply(kw)),
    ):
        return markets.get_sport_markets({"params": {"sport": "football"}})


_FIFA_IN_PART = {
    "status": True,
    "message": "",
    "data": {"markets": [{"id": "42"}], "warnings": [{"stage": "events", "message": "API error (503): upstream fetch failed"}]},
}


def test_the_football_count_is_from_each_read_s_status_not_from_its_message_text():
    # Every read failed but the FIFA keyword search, which found one market and says "fetch failed" in its warning.
    down = {"status": False, "message": "outage"}
    result = _football_reads(down, lambda kw: _FIFA_IN_PART if kw.get("query") else down)
    assert result["status"] is True
    assert [m["id"] for m in result["data"]["polymarket"]] == ["42"]
    assert "Results are incomplete: 16 of 17 reads failed and 1 of 17 reads answered only in part." in result["message"]


def test_a_clean_roll_up_with_one_read_in_part_does_not_count_a_failure():
    empty = {"status": True, "message": "", "data": {"markets": []}}
    result = _football_reads(empty, lambda kw: _FIFA_IN_PART if kw.get("query") else empty)
    assert result["message"].endswith("Results are incomplete: 1 of 17 reads answered only in part.")


def test_a_league_read_in_part_in_the_roll_up_is_said():
    empty = {"status": True, "message": "", "data": {"markets": []}}
    partial = {"status": True, "message": "", "data": {"markets": [], "warnings": [{"message": "API error (503): down"}]}}
    result = _football_reads(empty, lambda kw: partial if kw.get("sport") == "epl" else empty)
    assert result["data"]["warnings"] == ["Polymarket epl read only in part: API error (503): down"]


def test_a_single_league_count_is_from_each_read_s_status_not_from_its_message_text():
    from sports_skills import kalshi, polymarket
    from sports_skills.markets import _connector as markets

    with (
        patch.object(kalshi, "search_markets", return_value={"status": False, "message": "outage"}),
        patch.object(polymarket, "search_markets", return_value=_FIFA_IN_PART),
    ):
        result = markets.get_sport_markets({"params": {"sport": "nfl"}})
    assert result["status"] is True and result["data"]["polymarket_count"] == 1
    assert "Results are incomplete: 1 of 2 reads failed and 1 of 2 reads answered only in part." in result["message"]


def test_a_venue_read_in_part_that_still_priced_the_game_leaves_the_comparison_incomplete():
    from sports_skills.markets import _connector as markets

    sport_module = MagicMock()
    sport_module.get_game_summary.return_value = {
        "status": True,
        "data": {
            "game_info": {"start_time": "2026-01-15T00:30Z"},
            "competitors": [
                {"team": {"name": "Boston Celtics"}, "home_away": "home"},
                {"team": {"name": "Los Angeles Lakers"}, "home_away": "away"},
            ],
            "odds": {"home_odds": -150, "away_odds": 130},
        },
    }
    event = {
        "source": "prophetx",
        "event_id": "1",
        "title": "Los Angeles Lakers vs Boston Celtics",
        "scheduled": "2026-01-15T00:30Z",
        "markets": [
            {
                "title": "Moneyline",
                "type": "moneyline",
                "outcomes": [
                    {"outcome": "Los Angeles Lakers", "implied_probability": 0.4},
                    {"outcome": "Boston Celtics", "implied_probability": 0.6},
                ],
            }
        ],
    }

    def prophetx(*args, report=None, **kwargs):
        report.update(transport="ok", warnings=[{"message": "failure on page 2"}])
        return [event]

    with ExitStack() as stack:
        for label in ("kalshi_game", "polymarket", "novig", "gemini"):
            stack.enter_context(patch.object(markets, f"_search_{label}", lambda *a, report=None, **k: report.update(transport="skipped") or []))
        stack.enter_context(patch.object(markets, "_search_prophetx", prophetx))
        stack.enter_context(patch.object(markets, "_load_sport_module", return_value=sport_module))
        result = markets.compare_odds({"params": {"sport": "nba", "event_id": "123"}})
    data = result["data"]
    assert data["sources"]["prophetx"]["outcome"] == "ok"
    assert data["completeness"]["complete"] is False
    assert data["completeness"]["read_in_part"] == ["prophetx"]
    assert "The comparison is incomplete" in result["message"]


@pytest.mark.parametrize(("sport", "count"), [("nba", 2), ("football", 17)])
@pytest.mark.parametrize("key", ["failed_reasons", "truncated_reasons"])
def test_a_kalshi_listing_with_failed_series_is_said_in_the_sport_roll_up(sport, count, key):
    from sports_skills import kalshi, polymarket
    from sports_skills.markets import _connector as markets

    gap = {"status": True, "message": "", "data": {"markets": [{"ticker": "KXNBAGAME-X"}], key: ["KXNBA"]}}
    clean = {"status": True, "message": "", "data": {"markets": []}}
    with (
        patch.object(kalshi, "search_markets", side_effect=lambda **kw: gap if kw.get("sport") in ("nba", "epl") else clean),
        patch.object(polymarket, "search_markets", return_value=clean),
    ):
        result = markets.get_sport_markets({"params": {"sport": sport}})
    assert result["status"] is True
    assert f"Results are incomplete: 1 of {count} reads answered only in part." in result["message"]
    assert any("KXNBA" in w for w in result["data"]["warnings"])


class TestAGameMarketFromAListingReadInPart:
    """Page 2 of the game list failed; game 1 of a doubleheader got game 2's price and no warning."""

    @staticmethod
    def _venues(monkeypatch, tails, more):
        import json

        from sports_skills import _espn_base
        from sports_skills.kalshi import _connector as k

        def kalshi(url):
            if "cursor=" in url:
                return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
            rows = [_winner_market(tail, "BOS", 72) for tail in tails]
            events = [{"event_ticker": m["event_ticker"], "title": m["event_title"], "markets": [m]} for m in rows]
            return json.dumps({"events": events, "cursor": "more" if more else ""}).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(k, "_cache", {})
        monkeypatch.setattr(k, "_http_fetch", kalshi)
        monkeypatch.setattr(_espn_base, "_http_fetch", lambda *a, **kw: (json.dumps(_mlb_summary()).encode(), None))

    READERS = {
        "live tick": lambda: get_live_tick({"params": {"sport": "mlb", "event_id": "1"}}),
        "resolve": lambda: resolve_game_market({"params": {"sport": "mlb", "event_id": "1", "status": "open"}}),
    }

    @pytest.mark.parametrize("reader", list(READERS))
    def test_the_other_game_from_a_partial_list_is_refused_and_says_why(self, reader, monkeypatch):
        self._venues(monkeypatch, ["26JUL171910TBBOSG2"], more=True)
        result = self.READERS[reader]()
        assert result["status"] is False
        assert "read only in part" in result["message"] and "HTTP 503" in result["message"]

    @pytest.mark.parametrize("reader", list(READERS))
    def test_this_games_own_start_still_resolves_from_a_partial_list(self, reader, monkeypatch):
        self._venues(monkeypatch, ["26JUL171910TBBOSG2", "26JUL171335TBBOSG1"], more=True)
        result = self.READERS[reader]()
        assert result["status"] is True
        assert result["data"]["kalshi_ticker"] == "KXMLBGAME-26JUL171335TBBOSG1-BOS"
