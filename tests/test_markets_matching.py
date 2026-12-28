"""Tests for cross-venue matching and unified prices (markets module)."""

from unittest.mock import patch

import pytest

from sports_skills.markets._connector import (
    _list_gemini_games,
    _list_prophetx_games,
    _listing_titles_match,
    _parse_at_time,
    _parse_kalshi_game_event,
    _parse_poly_game_slug,
    _titles_match,
    get_market_price,
    get_price_history,
    match_markets,
)

# ============================================================
# Identifier Parsing
# ============================================================


class TestParseKalshiGameEvent:
    def test_with_time_component(self):
        assert _parse_kalshi_game_event("KXMLBGAME-26JUN062210NYMSD") == (
            "2026-06-06",
            "NYMSD",
        )

    def test_without_time_component(self):
        # World Cup game tickers carry no HHMM part.
        assert _parse_kalshi_game_event("KXWCGAME-26JUN27JORARG") == (
            "2026-06-27",
            "JORARG",
        )

    def test_non_game_ticker(self):
        assert _parse_kalshi_game_event("KXMLB-26") is None
        assert _parse_kalshi_game_event("KXMENWORLDCUP-26-FR") is None

    def test_empty(self):
        assert _parse_kalshi_game_event("") is None


class TestParsePolyGameSlug:
    def test_plain_slug(self):
        assert _parse_poly_game_slug("mlb-nym-sd-2026-06-06") == (
            "2026-06-06",
            "nym",
            "sd",
        )

    def test_suffixed_slug(self):
        # Props variants share the game prefix.
        assert _parse_poly_game_slug("fifwc-jor-arg-2026-06-27-exact-score") == (
            "2026-06-27",
            "jor",
            "arg",
        )

    def test_non_game_slug(self):
        assert _parse_poly_game_slug("will-france-win-the-world-cup") is None

    def test_empty(self):
        assert _parse_poly_game_slug("") is None


class TestTitlesMatch:
    def test_straight_orientation(self):
        assert _titles_match("Milwaukee vs Colorado", "Milwaukee Brewers vs. Colorado Rockies")

    def test_crossed_orientation(self):
        # Venues may list home/away in opposite order.
        assert _titles_match("Colorado vs Milwaukee", "Milwaukee Brewers vs. Colorado Rockies")

    def test_different_games(self):
        assert not _titles_match("Jordan vs Argentina", "Colombia vs. Portugal")

    def test_non_matchup_title(self):
        assert not _titles_match("Pro Baseball Champion", "Milwaukee vs. Colorado")

    def test_listing_accepts_reversed_club_aliases_without_confusing_manchester_teams(self):
        assert _listing_titles_match("Manchester City vs Chelsea", "Chelsea vs Man City", "epl")
        assert not _listing_titles_match("Manchester United vs Chelsea", "Chelsea vs Man City", "epl")


class TestParseAtTime:
    def test_none(self):
        assert _parse_at_time(None) is None

    def test_unix_int(self):
        assert _parse_at_time(1780500000) == 1780500000

    def test_numeric_string(self):
        assert _parse_at_time("1780500000") == 1780500000

    def test_iso_string(self):
        assert _parse_at_time("2026-06-01T00:00:00+00:00") == 1780272000

    def test_naive_iso_treated_as_utc(self):
        assert _parse_at_time("2026-06-01T00:00:00") == 1780272000


# ============================================================
# match_markets (mocked venues)
# ============================================================

_KALSHI_EVENTS = {
    "status": True,
    "data": {
        "events": [
            {
                "event_ticker": "KXMLBGAME-26JUN062210NYMSD",
                "title": "New York M vs San Diego",
                "markets": [
                    {"ticker": "KXMLBGAME-26JUN062210NYMSD-NYM"},
                    {"ticker": "KXMLBGAME-26JUN062210NYMSD-SD"},
                ],
            },
            {
                "event_ticker": "KXMLBGAME-26JUN062110MILCOL",
                "title": "Milwaukee vs Colorado",
                "markets": [{"ticker": "KXMLBGAME-26JUN062110MILCOL-MIL"}],
            },
            # Futures event — must be ignored, not unmatched.
            {"event_ticker": "KXMLB-26", "title": "Pro Baseball Champion"},
        ]
    },
}

_POLY_EVENTS = {
    "status": True,
    "data": {
        "events": [
            {
                "id": "100",
                "slug": "mlb-nym-sd-2026-06-06",
                "title": "New York Mets vs. San Diego Padres",
                "markets": [
                    {
                        "question": "Mets vs. Padres",
                        "sports_market_type": "moneyline",
                        "clob_token_ids": ["t1", "t2"],
                        "outcomes": [{"name": "New York Mets"}, {"name": "San Diego Padres"}],
                    }
                ],
            },
            {
                # Different team codes than Kalshi's MILCOL would produce
                # via code join — forces the title fallback.
                "id": "200",
                "slug": "mlb-brew-rock-2026-06-06",
                "title": "Milwaukee Brewers vs. Colorado Rockies",
                "markets": [
                    {
                        "question": "Brewers vs. Rockies",
                        "sports_market_type": "moneyline",
                        "clob_token_ids": ["t3", "t4"],
                        "outcomes": [{"name": "Milwaukee Brewers"}, {"name": "Colorado Rockies"}],
                    }
                ],
            },
            {
                "id": "300",
                "slug": "mlb-atl-cws-2026-06-06",
                "title": "Atlanta Braves vs. Chicago White Sox",
                "markets": [],
            },
        ]
    },
}


@pytest.fixture(autouse=True)
def _no_other_venue_listings(monkeypatch):
    """match_markets never reaches Novig, ProphetX or Gemini unless a test stubs them."""
    for name in ("novig", "prophetx", "gemini"):
        monkeypatch.setattr(f"sports_skills.markets._connector._list_{name}_games", lambda _sport: [])


class TestMatchMarkets:
    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_code_and_title_matching(self, mock_kalshi, mock_poly):
        mock_kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
        mock_poly.get_sports_events.return_value = _POLY_EVENTS

        result = match_markets({"params": {"sport": "mlb"}})
        mock_poly.get_sports_events.assert_called_once_with(sport="mlb", limit=100)
        mock_poly.get_todays_events.assert_not_called()

        assert result["status"] is True
        data = result["data"]
        assert data["match_count"] == 2

        by_ticker = {m["kalshi"]["event_ticker"]: m for m in data["matches"]}
        code_match = by_ticker["KXMLBGAME-26JUN062210NYMSD"]
        assert code_match["match_method"] == "code"
        assert code_match["polymarket"]["slug"] == "mlb-nym-sd-2026-06-06"
        assert code_match["polymarket"]["markets"][0]["token_ids"] == ["t1", "t2"]

        title_match = by_ticker["KXMLBGAME-26JUN062110MILCOL"]
        assert title_match["match_method"] == "title"
        assert title_match["polymarket"]["slug"] == "mlb-brew-rock-2026-06-06"

        # Futures event ignored entirely; the unmatched poly game listed.
        assert data["unmatched"]["kalshi"] == []
        assert data["unmatched"]["polymarket"] == ["mlb-atl-cws-2026-06-06"]

    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_date_filter(self, mock_kalshi, mock_poly):
        mock_kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
        mock_poly.get_sports_events.return_value = _POLY_EVENTS

        result = match_markets({"params": {"sport": "mlb", "date": "2030-01-01"}})

        assert result["status"] is True
        assert result["data"]["match_count"] == 0

    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_canonical_event_upgrade(self, mock_kalshi, mock_poly):
        # The listed poly event is a props variant without moneylines;
        # match_markets must fetch the canonical slug for token ids.
        mock_kalshi.return_value = [
            {
                "event_ticker": "KXWCGAME-26JUN27JORARG",
                "title": "Jordan vs Argentina",
                "markets": [{"ticker": "KXWCGAME-26JUN27JORARG-JOR"}],
            }
        ]
        mock_poly.get_sports_events.return_value = {
            "status": True,
            "data": {
                "events": [
                    {
                        "id": "401",
                        "slug": "fifwc-jor-arg-2026-06-27-exact-score",
                        "title": "Jordan vs. Argentina - Exact Score",
                        "markets": [
                            {"sports_market_type": "soccer_exact_score"}
                        ],
                    }
                ]
            },
        }
        mock_poly.get_event_details.return_value = {
            "status": True,
            "data": {
                "id": "400",
                "slug": "fifwc-jor-arg-2026-06-27",
                "title": "Jordan vs. Argentina",
                "markets": [
                    {
                        "question": "Will Jordan vs. Argentina end in a draw?",
                        "sports_market_type": "moneyline",
                        "clob_token_ids": ["d1", "d2"],
                        "outcomes": [{"name": "Yes"}, {"name": "No"}],
                    }
                ],
            },
        }

        result = match_markets({"params": {"sport": "worldcup"}})

        assert result["status"] is True
        match = result["data"]["matches"][0]
        assert match["polymarket"]["slug"] == "fifwc-jor-arg-2026-06-27"
        assert match["polymarket"]["markets"][0]["token_ids"] == ["d1", "d2"]
        mock_poly.get_event_details.assert_called_once_with(
            slug="fifwc-jor-arg-2026-06-27"
        )

    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_other_venues_attached(self, mock_kalshi, mock_poly, monkeypatch):
        mock_kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
        mock_poly.get_sports_events.return_value = _POLY_EVENTS
        mod = "sports_skills.markets._connector"
        # 22:10 ET on Jun 6 is 02:10 UTC on Jun 7.
        mets = {"event_id": "nv1", "title": "New York Mets @ San Diego Padres", "start_time": "2026-06-07T02:10:00Z"}
        monkeypatch.setattr(f"{mod}._list_novig_games", lambda _s: [mets])
        monkeypatch.setattr(
            f"{mod}._list_prophetx_games",
            lambda _s: [
                {"event_id": 7, "title": "Milwaukee Brewers at Colorado Rockies", "start_time": "2026-06-07T01:10:00Z"},
                # Same matchup a day later: a different meeting, never attached.
                {"event_id": 8, "title": "Milwaukee Brewers at Colorado Rockies", "start_time": "2026-06-08T01:10:00Z"},
            ],
        )
        monkeypatch.setattr(f"{mod}._list_gemini_games", lambda _s: None)

        data = match_markets({"params": {"sport": "mlb"}})["data"]
        by_ticker = {m["kalshi"]["event_ticker"]: m for m in data["matches"]}

        nym = by_ticker["KXMLBGAME-26JUN062210NYMSD"]
        assert nym["novig"] == mets
        assert nym["prophetx"] is None
        assert nym["gemini"] is None
        mil = by_ticker["KXMLBGAME-26JUN062110MILCOL"]
        assert mil["prophetx"]["event_id"] == 7
        assert mil["novig"] is None

    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_consecutive_days_pick_the_venue_day(self, mock_kalshi, mock_poly, monkeypatch):
        mock_kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
        mock_poly.get_sports_events.return_value = _POLY_EVENTS
        # Both fit Jun 6 (one by UTC day, one by venue day); only one is played on it.
        games = [
            {"event_id": "a", "title": "Mets vs Padres", "start_time": "2026-06-06T02:10:00Z"},
            {"event_id": "b", "title": "Mets vs Padres", "start_time": "2026-06-07T02:10:00Z"},
        ]
        monkeypatch.setattr("sports_skills.markets._connector._list_novig_games", lambda _s: games)

        data = match_markets({"params": {"sport": "mlb"}})["data"]
        nym = next(m for m in data["matches"] if m["kalshi"]["event_ticker"].endswith("NYMSD"))
        assert nym["novig"]["event_id"] == "b"

    @pytest.mark.parametrize(
        "title,start",
        [
            ("Mets vs Padres", "2026-06-06T02:10:00Z"),  # previous evening in New York
            ("Mets vs Padres", "2026-06-06T18:10:00Z"),  # earlier game of a doubleheader
            ("New York Yankees @ San Diego Padres", "2026-06-07T02:10:00Z"),
            ({"en": "Mets vs Padres"}, "2026-06-07T02:10:00Z"),
        ],
    )
    def test_lone_listing_must_be_this_game(self, monkeypatch, title, start):
        listing = patch("sports_skills.markets._connector._kalshi_game_listing")
        with listing as kalshi, patch("sports_skills.polymarket") as poly:
            kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
            poly.get_sports_events.return_value = _POLY_EVENTS
            game = {"event_id": 1, "title": title, "start_time": start}
            monkeypatch.setattr("sports_skills.markets._connector._list_novig_games", lambda _s: [game])
            data = match_markets({"params": {"sport": "mlb"}})["data"]
        assert data["match_count"] == 2
        assert all(m["novig"] is None for m in data["matches"])

    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_untimed_ticker_uses_venue_day_and_refuses_ambiguity(self, kalshi, poly, monkeypatch):
        kalshi.return_value = [{"event_ticker": "KXNBAGAME-26DEC12MILMEM", "title": "Milwaukee vs Memphis"}]
        poly.get_sports_events.return_value = {
            "status": True,
            "data": {"events": [{"slug": "nba-mil-mem-2026-12-12", "title": "Bucks vs. Grizzlies"}]},
        }
        game = {"event_id": 1, "title": "Memphis Grizzlies @ Milwaukee Bucks", "start_time": "2026-12-12T01:00:00Z"}
        games = [game]
        monkeypatch.setattr("sports_skills.markets._connector._list_novig_games", lambda _s: games)
        request = {"params": {"sport": "nba"}}
        assert match_markets(request)["data"]["matches"][0]["novig"] is None
        games.append(dict(game, event_id=2, start_time="2026-12-13T01:00:00Z"))
        assert match_markets(request)["data"]["matches"][0]["novig"]["event_id"] == 2
        games.append(dict(game, event_id=3, start_time="2026-12-12T20:00:00Z"))
        data = match_markets(request)["data"]
        assert data["matches"][0]["novig"] is None
        assert any("Novig" in w and "2 events" in w for w in data["warnings"])

    @patch("sports_skills.prophetx.search_markets", side_effect=AssertionError("no market requests"))
    @patch("sports_skills.prophetx._connector._fetch_events_paged")
    @patch("sports_skills.prophetx._connector._scan_tournaments")
    def test_prophetx_uses_the_league_schedule(self, scan, fetch_events, _search):
        scan.return_value = ([{"id": 1, "name": "MLB"}, {"id": 2, "name": "MLB Props"}], None)
        game = {
            "name": "Mets at Padres",
            "scheduled": "2026-06-07T02:10:00Z",
            "competitors": [{"seq": 0, "name": "Padres"}, {"seq": 1, "name": "Mets"}],
        }
        events = [dict(game, id=n) for n in range(1, 8)]
        events.extend([dict(game, id=None), {"id": 10, "name": "World Series Winner"}])
        fetch_events.return_value = (events, None)
        games = _list_prophetx_games("mlb")
        assert len(games) == 7
        assert games[-1] == {"event_id": 7, "title": "Mets at Padres", "start_time": game["scheduled"]}
        fetch_events.assert_called_once_with(1, 100, warnings=[])
        fetch_events.return_value = ([], {"status": False, "message": "offline"})
        with pytest.raises(RuntimeError, match="offline"):
            _list_prophetx_games("mlb")

    @patch("sports_skills.prophetx._connector._request")
    @patch("sports_skills.prophetx._connector._scan_tournaments")
    def test_prophetx_schedule_read_only_in_part_is_a_failed_listing(self, scan, request):
        # Page one of the league's events answers and page two fails: these are not all of its games.
        scan.return_value = ([{"id": 1, "name": "MLB"}], None)
        game = {"name": "Mets at Padres", "competitors": [{"seq": 0, "name": "Padres"}, {"seq": 1, "name": "Mets"}]}
        request.side_effect = lambda endpoint, params=None, ttl=60: (
            {"error": True, "status_code": 503, "message": "HTTP 503"}
            if (params or {}).get("next")
            else {"data": [dict(game, id=1)], "next": "p2"}
        )
        with pytest.raises(RuntimeError, match="incomplete"):
            _list_prophetx_games("mlb")

    @patch("sports_skills.prophetx._connector._fetch_events_paged", side_effect=AssertionError("no event reads"))
    @patch("sports_skills.prophetx._connector._request")
    def test_prophetx_directory_read_only_in_part_is_a_failed_listing(self, request, _events):
        # Directory page one lists only another league and page two fails: the league may be on page two.
        request.side_effect = lambda endpoint, params=None, ttl=60: (
            {"error": True, "status_code": 503, "message": "HTTP 503"}
            if (params or {}).get("next")
            else {"next": 2, "data": {"tournaments": [{"id": 40, "name": "NBA", "sport": {"id": 2, "name": "Basketball"}}]}}
        )
        with pytest.raises(RuntimeError, match="tournament directory stopped at a failed page"):
            _list_prophetx_games("mlb")

    @patch("sports_skills.polymarket")
    @patch("sports_skills.markets._connector._kalshi_game_listing")
    def test_other_venue_failure_is_a_warning(self, mock_kalshi, mock_poly, monkeypatch):
        mock_kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
        mock_poly.get_sports_events.return_value = _POLY_EVENTS

        def boom(_sport):
            raise RuntimeError("Gemini API error")

        monkeypatch.setattr("sports_skills.markets._connector._list_gemini_games", boom)

        result = match_markets({"params": {"sport": "mlb"}})
        assert result["status"] is True
        assert result["data"]["match_count"] == 2
        assert all(m["gemini"] is None for m in result["data"]["matches"])
        assert any("Gemini listing failed" in w for w in result["data"].get("warnings") or [])

    @patch("sports_skills.gemini.get_events")
    def test_gemini_listing_keeps_only_the_game_moneyline(self, mock_get_events):
        def event(name, kind, scope):
            return {
                "ticker": name,
                "name": name,
                "start_time": "2026-12-12T17:30:00Z",
                "market_type": kind,
                "market_subject": "contest",
                "market_scope": scope,
            }

        mock_get_events.return_value = {
            "status": True,
            "data": {
                "events": [
                    event("Chelsea vs Man City", "moneyline", "regulation"),
                    event("Chelsea vs Man City: Total Goals", "total", "regulation"),
                    event("Chelsea vs Man City: First Half", "moneyline", "half"),
                ]
            },
        }
        assert [g["title"] for g in _list_gemini_games("epl")] == ["Chelsea vs Man City"]
        assert _list_gemini_games("cricket") is None

    @patch("sports_skills.gemini.get_events")
    def test_incomplete_gemini_listing_is_reported(self, get_events):
        get_events.return_value = {"status": True, "data": {"warnings": [{"message": "incomplete"}], "events": []}}
        with pytest.raises(RuntimeError, match="incomplete"):
            _list_gemini_games("nba")

    def test_unsupported_sport(self):
        result = match_markets({"params": {"sport": "cricket"}})
        assert result["status"] is False
        assert "not available on both venues" in result["message"]

    def test_missing_sport(self):
        result = match_markets({"params": {}})
        assert result["status"] is False


# ============================================================
# get_market_price (mocked venues)
# ============================================================


class TestGetMarketPrice:
    @patch("sports_skills.kalshi")
    def test_kalshi_current_dollars_payload(self, mock_kalshi):
        mock_kalshi.get_market.return_value = {
            "status": True,
            "data": {"last_price_dollars": "0.1700", "yes_bid_dollars": "0.1600"},
        }

        result = get_market_price(
            {"params": {"venue": "kalshi", "ticker": "KXMENWORLDCUP-26-FR"}}
        )

        assert result["status"] is True
        assert result["data"]["yes"]["price"] == 0.17
        assert result["data"]["no"]["price"] == 0.83
        assert result["data"]["source"] == "last_price"

    @patch("sports_skills.kalshi")
    def test_kalshi_at_time_uses_candlesticks(self, mock_kalshi):
        mock_kalshi.get_market_candlesticks.return_value = {
            "status": True,
            "data": {
                "candlesticks": [
                    {
                        "end_period_ts": 1779900000,
                        "price": {"close_dollars": "0.2000"},
                    },
                    {
                        "end_period_ts": 1779940800,
                        "price": {"close_dollars": "0.1650"},
                    },
                ]
            },
        }

        result = get_market_price(
            {
                "params": {
                    "venue": "kalshi",
                    "ticker": "KXMENWORLDCUP-26-FR",
                    "at_time": 1779950000,
                }
            }
        )

        assert result["status"] is True
        assert result["data"]["yes"]["price"] == 0.165
        assert result["data"]["yes"]["at_time"] == 1779940800
        assert result["data"]["source"] == "candlestick"
        # Series ticker derived from the market ticker prefix.
        call = mock_kalshi.get_market_candlesticks.call_args
        assert call.kwargs["series_ticker"] == "KXMENWORLDCUP"

    @patch("sports_skills.polymarket")
    def test_polymarket_current_midpoint(self, mock_poly):
        mock_poly.get_market_prices.return_value = {
            "status": True,
            "data": {"token_id": "t1", "midpoint": 0.52},
        }

        result = get_market_price(
            {"params": {"venue": "polymarket", "token_id": "t1"}}
        )

        assert result["status"] is True
        assert result["data"]["yes"]["price"] == 0.52
        assert result["data"]["no"]["price"] == 0.48
        assert result["data"]["source"] == "midpoint"

    @patch("sports_skills.polymarket")
    def test_polymarket_at_time_uses_history(self, mock_poly):
        mock_poly.get_price_history.return_value = {
            "status": True,
            "data": {
                "history": [
                    {"t": 1779900000, "p": 0.4},
                    {"t": 1779940800, "p": 0.45},
                    {"t": 1780000000, "p": 0.6},  # after at_time — excluded
                ]
            },
        }

        result = get_market_price(
            {
                "params": {
                    "venue": "polymarket",
                    "token_id": "t1",
                    "at_time": 1779950000,
                }
            }
        )

        assert result["status"] is True
        assert result["data"]["yes"]["price"] == 0.45
        assert result["data"]["yes"]["at_time"] == 1779940800
        assert result["data"]["source"] == "history"

    @staticmethod
    def _poly_as_of(mock_poly, history, at_time=1500):
        mock_poly.get_price_history.return_value = {
            "status": True,
            "data": {"history": history},
        }
        return get_market_price(
            {"params": {"venue": "polymarket", "token_id": "t1", "at_time": at_time}}
        )

    @patch("sports_skills.polymarket")
    def test_polymarket_at_time_skips_later_row_without_price(self, mock_poly):
        # A later in-window row with no usable "p" must not surface as a false
        # 0.0; the older valid quote is used with ITS timestamp, and a valid
        # quote after at_time is never selected.
        result = self._poly_as_of(
            mock_poly,
            [
                {"t": 1000, "p": 0.68},
                {"t": 1200},  # missing p
                {"t": 1300, "p": None},
                {"t": 1400, "p": "abc"},
                {"t": 2000, "p": 0.9},  # after at_time — excluded
            ],
        )

        assert result["status"] is True
        assert result["data"]["yes"] == {"price": 0.68, "at_time": 1000}
        assert result["data"]["no"] == {"price": 0.32, "at_time": 1000}
        assert result["data"]["source"] == "history"

    @patch("sports_skills.polymarket")
    def test_polymarket_at_time_all_invalid_is_no_price_error(self, mock_poly):
        result = self._poly_as_of(
            mock_poly,
            [
                {"t": 1000},
                {"t": 1100, "p": None},
                {"t": 1200, "p": "abc"},
                {"t": 2000, "p": 0.9},  # valid but after at_time
            ],
        )

        assert result["status"] is False
        assert "No Polymarket price found for token at or before 1500" in result["message"]

    @patch("sports_skills.polymarket")
    def test_polymarket_at_time_keeps_genuine_zero(self, mock_poly):
        result = self._poly_as_of(
            mock_poly,
            [{"t": 1000, "p": 0.68}, {"t": 1100, "p": 0}, {"t": 1200}],
        )

        assert result["status"] is True
        assert result["data"]["yes"] == {"price": 0.0, "at_time": 1100}

    def test_invalid_venue(self):
        result = get_market_price({"params": {"venue": "espn", "ticker": "X"}})
        assert result["status"] is False

    def test_missing_identifier(self):
        assert get_market_price({"params": {"venue": "kalshi"}})["status"] is False
        assert get_market_price({"params": {"venue": "polymarket"}})["status"] is False

    def test_bad_at_time(self):
        result = get_market_price(
            {"params": {"venue": "kalshi", "ticker": "X", "at_time": "yesterday"}}
        )
        assert result["status"] is False


# ============================================================
# get_price_history (mocked venues)
# ============================================================


class TestGetPriceHistory:
    @patch("sports_skills.kalshi")
    def test_kalshi_candles_to_points(self, mock_kalshi):
        mock_kalshi.get_market_candlesticks.return_value = {
            "status": True,
            "data": {
                "candlesticks": [
                    {"end_period_ts": 200, "price": {"close_dollars": "0.2000"}},
                    {"end_period_ts": 100, "price": {"close_dollars": "0.1800"}},
                    {"end_period_ts": 300, "price": {}},  # no close — dropped
                ]
            },
        }

        result = get_price_history(
            {
                "params": {
                    "venue": "kalshi",
                    "ticker": "KXMENWORLDCUP-26-FR",
                    "interval": "1d",
                    "start_time": 1,
                    "end_time": 1000,
                }
            }
        )

        assert result["status"] is True
        points = result["data"]["points"]
        assert points == [
            {"timestamp": 100, "price": 0.18},
            {"timestamp": 200, "price": 0.2},
        ]
        call = mock_kalshi.get_market_candlesticks.call_args
        assert call.kwargs["period_interval"] == 1440

    @patch("sports_skills.polymarket")
    def test_polymarket_history_window_filter(self, mock_poly):
        mock_poly.get_price_history.return_value = {
            "status": True,
            "data": {
                "history": [
                    {"t": 50, "p": 0.3},  # before window — dropped
                    {"t": 150, "p": 0.4},
                    {"t": 950, "p": 0.5},
                    {"t": 1500, "p": 0.6},  # after window — dropped
                ]
            },
        }

        result = get_price_history(
            {
                "params": {
                    "venue": "polymarket",
                    "token_id": "t1",
                    "interval": "1h",
                    "start_time": 100,
                    "end_time": 1000,
                }
            }
        )

        assert result["status"] is True
        # The requested window is sent upstream as explicit bounds; a coarse
        # CLOB interval preset would fetch the wrong span.
        mock_poly.get_price_history.assert_called_once()
        call = mock_poly.get_price_history.call_args
        assert call.kwargs["start_time"] == 100
        assert call.kwargs["end_time"] == 1000
        assert call.kwargs["fidelity"] == 60
        assert "interval" not in call.kwargs
        # Upstream may still return rows outside the window; they stay dropped.
        assert result["data"]["points"] == [
            {"timestamp": 150, "price": 0.4},
            {"timestamp": 950, "price": 0.5},
        ]

    @patch("sports_skills.polymarket")
    def test_polymarket_wide_window_falls_back_to_interval_preset(self, mock_poly):
        # CLOB rejects absolute spans over ~15 days, so a 20-day window keeps
        # the former relative preset and says coverage may be partial.
        end = 100 + 20 * 86400
        mock_poly.get_price_history.return_value = {
            "status": True,
            "data": {
                "history": [
                    {"t": 50, "p": 0.3},  # before window — dropped
                    {"t": 100, "p": 0.4},  # inclusive start
                    {"t": end, "p": 0.5},  # inclusive end
                    {"t": end + 1, "p": 0.6},  # after window — dropped
                ]
            },
        }

        result = get_price_history(
            {
                "params": {
                    "venue": "polymarket",
                    "token_id": "t1",
                    "interval": "1m",
                    "start_time": 100,
                    "end_time": end,
                }
            }
        )

        mock_poly.get_price_history.assert_called_once_with(token_id="t1", interval="1m", fidelity=10)
        assert result["status"] is True
        assert result["data"]["points"] == [
            {"timestamp": 100, "price": 0.4},
            {"timestamp": end, "price": 0.5},
        ]
        assert result["data"]["coverage"] == "possibly_partial"
        assert "may be partial" in result["data"]["warnings"][0]
        assert "may be partial" in result["message"]

    @patch("sports_skills.polymarket")
    def test_polymarket_history_missing_price_not_zero(self, mock_poly):
        # Upstream sent {"t": 1000} with no "p"; it surfaced as a false 0.0
        # price. A point without a usable price must be dropped, while a
        # genuine 0 and a valid price are kept.
        mock_poly.get_price_history.return_value = {
            "status": True,
            "data": {
                "history": [
                    {"t": 1000},  # missing p — dropped
                    {"t": 1001, "p": 0.68},
                    {"t": 1002, "p": 0},  # genuine zero — kept
                    {"t": 1003, "p": None},  # null p — dropped
                    {"t": 1004, "p": "abc"},  # malformed p — dropped
                    {"t": 1005, "p": -0.1},
                    {"t": 1006, "p": 1.1},
                    {"t": 1007, "p": float("nan")},
                    {"t": float("inf"), "p": 0.5},
                ]
            },
        }

        result = get_price_history(
            {
                "params": {
                    "venue": "polymarket",
                    "token_id": "t1",
                    "interval": "1h",
                    "start_time": 1,
                    "end_time": 2000,
                }
            }
        )

        assert result["status"] is True
        assert result["data"]["points"] == [
            {"timestamp": 1001, "price": 0.68},
            {"timestamp": 1002, "price": 0.0},
        ]
        assert result["data"]["count"] == 2

    def test_invalid_interval(self):
        result = get_price_history(
            {"params": {"venue": "kalshi", "ticker": "X", "interval": "5m"}}
        )
        assert result["status"] is False

    def test_start_after_end(self):
        result = get_price_history(
            {
                "params": {
                    "venue": "kalshi",
                    "ticker": "X",
                    "start_time": 1000,
                    "end_time": 100,
                }
            }
        )
        assert result["status"] is False


# ============================================================
# Kalshi candle validation (history + as-of)
# ============================================================

_KALSHI_TICKER = "KXMENWORLDCUP-26-FR"

# Each of these must be skipped, never priced and never crash the lookup.
_INVALID_KALSHI_CANDLES = {
    "missing_price_block": {"end_period_ts": 900},
    "empty_price_block": {"end_period_ts": 900, "price": {}},
    "nan_close": {"end_period_ts": 900, "price": {"close_dollars": "NaN"}},
    "inf_close": {"end_period_ts": 900, "price": {"close_dollars": "inf"}},
    "neg_inf_close": {"end_period_ts": 900, "price": {"close_dollars": "-inf"}},
    "close_above_one": {"end_period_ts": 900, "price": {"close_dollars": "1.5000"}},
    "close_below_zero": {"end_period_ts": 900, "price": {"close_dollars": "-0.1000"}},
    "legacy_cents_above_100": {"end_period_ts": 900, "price": {"close": 150}},
    "legacy_cents_negative": {"end_period_ts": 900, "price": {"close": -5}},
    "legacy_cents_nan": {"end_period_ts": 900, "price": {"close": "NaN"}},
    "garbage_timestamp": {"end_period_ts": "garbage", "price": {"close_dollars": "0.3000"}},
    "none_timestamp": {"end_period_ts": None, "price": {"close_dollars": "0.3000"}},
    "nan_timestamp": {"end_period_ts": float("nan"), "price": {"close_dollars": "0.3000"}},
    "inf_timestamp": {"end_period_ts": float("inf"), "price": {"close_dollars": "0.3000"}},
}


def _kalshi_candles(mock_kalshi, candles):
    mock_kalshi.get_market_candlesticks.return_value = {
        "status": True,
        "data": {"candlesticks": candles},
    }


def _kalshi_history(start_time=100, end_time=1000):
    return get_price_history(
        {
            "params": {
                "venue": "kalshi",
                "ticker": _KALSHI_TICKER,
                "interval": "1h",
                "start_time": start_time,
                "end_time": end_time,
            }
        }
    )


def _kalshi_as_of(at_time=1000):
    return get_market_price({"params": {"venue": "kalshi", "ticker": _KALSHI_TICKER, "at_time": at_time}})


class TestKalshiHistoryCandleValidation:
    @patch("sports_skills.kalshi")
    def test_keeps_zero_and_legacy_cents_skips_invalid_and_post_cutoff(self, mock_kalshi):
        _kalshi_candles(
            mock_kalshi,
            [
                {"end_period_ts": 100, "price": {"close_dollars": "0.0000"}},  # genuine zero
                {"end_period_ts": 200, "price": {"close": 42}},  # legacy cents
                {"end_period_ts": 300, "price": {"close": 0}},  # legacy genuine zero
                *_INVALID_KALSHI_CANDLES.values(),
                {"end_period_ts": 950, "price": {"close_dollars": "0.6000"}},
                # Upstream returned it, but it is past end_time.
                {"end_period_ts": 1500, "price": {"close_dollars": "0.9000"}},
            ],
        )

        result = _kalshi_history()

        assert result["status"] is True
        assert result["data"]["points"] == [
            {"timestamp": 100, "price": 0.0},
            {"timestamp": 200, "price": 0.42},
            {"timestamp": 300, "price": 0.0},
            {"timestamp": 950, "price": 0.6},
        ]
        assert result["data"]["count"] == 4

    @pytest.mark.parametrize("case", sorted(_INVALID_KALSHI_CANDLES))
    @patch("sports_skills.kalshi")
    def test_each_invalid_candle_is_skipped(self, mock_kalshi, case):
        _kalshi_candles(
            mock_kalshi,
            [
                {"end_period_ts": 500, "price": {"close_dollars": "0.2500"}},
                _INVALID_KALSHI_CANDLES[case],
            ],
        )

        result = _kalshi_history()

        assert result["status"] is True
        assert result["data"]["points"] == [{"timestamp": 500, "price": 0.25}]

    @patch("sports_skills.kalshi")
    def test_post_cutoff_candle_alone_yields_no_points(self, mock_kalshi):
        _kalshi_candles(mock_kalshi, [{"end_period_ts": 1001, "price": {"close_dollars": "0.5000"}}])

        result = _kalshi_history(end_time=1000)

        assert result["status"] is True
        assert result["data"]["points"] == []


class TestKalshiAsOfCandleValidation:
    @patch("sports_skills.kalshi")
    def test_genuine_zero_close_is_the_price(self, mock_kalshi):
        _kalshi_candles(
            mock_kalshi,
            [
                {"end_period_ts": 500, "price": {"close_dollars": "0.4000"}},
                {"end_period_ts": 900, "price": {"close_dollars": "0.0000"}},
            ],
        )

        result = _kalshi_as_of(1000)

        assert result["status"] is True
        assert result["data"]["yes"] == {"price": 0.0, "at_time": 900}
        assert result["data"]["no"] == {"price": 1.0, "at_time": 900}
        assert result["data"]["source"] == "candlestick"

    @patch("sports_skills.kalshi")
    def test_legacy_cents_close_is_scaled(self, mock_kalshi):
        _kalshi_candles(mock_kalshi, [{"end_period_ts": 900, "price": {"close": 42}}])

        result = _kalshi_as_of(1000)

        assert result["status"] is True
        assert result["data"]["yes"] == {"price": 0.42, "at_time": 900}

    @patch("sports_skills.kalshi")
    def test_candle_after_at_time_is_ignored(self, mock_kalshi):
        # Upstream may hand back a candle closing past the requested instant;
        # pricing from it would leak the future into an as-of answer.
        _kalshi_candles(
            mock_kalshi,
            [
                {"end_period_ts": 900, "price": {"close_dollars": "0.3000"}},
                {"end_period_ts": 1001, "price": {"close_dollars": "0.9000"}},
            ],
        )

        result = _kalshi_as_of(1000)

        assert result["status"] is True
        assert result["data"]["yes"] == {"price": 0.3, "at_time": 900}

    @patch("sports_skills.kalshi")
    def test_only_post_cutoff_candles_is_an_error(self, mock_kalshi):
        _kalshi_candles(mock_kalshi, [{"end_period_ts": 1001, "price": {"close_dollars": "0.9000"}}])

        result = _kalshi_as_of(1000)

        assert result["status"] is False

    @pytest.mark.parametrize("case", sorted(_INVALID_KALSHI_CANDLES))
    @patch("sports_skills.kalshi")
    def test_invalid_newest_candle_falls_back_to_older_valid(self, mock_kalshi, case):
        # The invalid candle (ts 900, or an unusable ts) must not shadow the
        # older valid close.
        _kalshi_candles(
            mock_kalshi,
            [
                {"end_period_ts": 500, "price": {"close_dollars": "0.2500"}},
                _INVALID_KALSHI_CANDLES[case],
            ],
        )

        result = _kalshi_as_of(1000)

        assert result["status"] is True
        assert result["data"]["yes"] == {"price": 0.25, "at_time": 500}

    @pytest.mark.parametrize("case", sorted(_INVALID_KALSHI_CANDLES))
    @patch("sports_skills.kalshi")
    def test_only_invalid_candles_is_an_error(self, mock_kalshi, case):
        _kalshi_candles(mock_kalshi, [_INVALID_KALSHI_CANDLES[case]])

        result = _kalshi_as_of(1000)

        assert result["status"] is False


# ============================================================
# polymarket.get_price_history request boundary
# ============================================================


class TestPolymarketPriceHistoryRequest:
    """Polymarket retired the CLOB's /prices-history (410); the Data API v2 has the prices now."""

    @staticmethod
    def _asked(params, *replies, markets=None, token_id="t1"):
        from sports_skills import polymarket

        markets = list(markets) if markets is not None else [[{"id": "1", "slug": "m"}]]
        with (
            patch("sports_skills.polymarket._connector._data_request", side_effect=list(replies) or [{"data": []}] * 2) as read,
            patch("sports_skills.polymarket._connector._gamma_request", side_effect=markets) as gamma,
        ):
            result = polymarket.get_price_history(token_id=token_id, **params)
        assert all(call.args == ("/v2/prices-history",) for call in read.call_args_list)
        asked = [call.kwargs["params"] for call in gamma.call_args_list]
        assert all(call.args == ("/markets",) for call in gamma.call_args_list)
        assert asked == [{"clob_token_ids": token_id, "closed": c} for c in ("false", "true")][: len(asked)]
        return result, [call.kwargs["params"] for call in read.call_args_list], len(asked)

    _EMPTY = ({"start_time": 100, "end_time": 1000}, {"data": []}, {"data": []})
    _GONE = "No Polymarket market has the token id '{}'. Take it from a market's clob_token_ids."

    @pytest.mark.parametrize(
        "token_id, markets",
        [
            ("12345", [[], []]),  # neither the open nor the closed markets have it
            ("bad-token", [{"error": True, "status_code": 422, "message": '{"error":"invalid clob token ids"}'}]),
        ],
    )
    def test_an_id_that_is_no_markets_token_is_an_error(self, token_id, markets):
        # The Data API answers any id with an empty list.
        result, _, checks = self._asked(*self._EMPTY, markets=markets, token_id=token_id)
        assert result["status"] is False and result["message"] == self._GONE.format(token_id)
        assert checks == len(markets)

    @pytest.mark.parametrize(
        "markets, checks",
        [
            ([[{"id": "1", "slug": "open"}]], 1),
            # A market closed years ago is only listed when closed ones are asked for.
            ([[], [{"id": "2", "slug": "four-will-the-canadiens-or-lightning-win-the-stanley-cup-finals"}]], 2),
            ([{"error": True, "message": "timed out"}], 1),
            ([{"error": True, "status_code": 429, "message": "slow down"}], 1),
            ([[], {"error": True, "status_code": 500, "message": "down"}], 2),
        ],
    )
    def test_a_market_with_no_trades_or_a_check_that_fails_is_still_an_empty_success(self, markets, checks):
        result, _, asked = self._asked(*self._EMPTY, markets=markets)
        assert result["status"] is True and result["data"]["history"] == [] and asked == checks

    def test_a_history_with_points_asks_nothing_more(self):
        reply = {"data": [{"timestamp": 160, "price": 0.415, "resolution_seconds": 60}]}
        assert self._asked({"start_time": 100, "end_time": 1000, "fidelity": 1}, reply)[2] == 0

    def test_a_window_is_asked_by_its_bounds_and_points_keep_their_shape(self):
        reply = {"data": [{"timestamp": 160, "price": 0.415, "resolution_seconds": 60}]}
        result, asked, _ = self._asked({"start_time": 100, "end_time": 1000, "fidelity": 1}, reply)
        assert asked == [{"token_id": "t1", "start": 100, "end": 1000, "bucket_seconds": 60}]
        assert result["data"]["history"] == [{"t": 160, "p": 0.415}]

    def test_an_end_alone_gets_the_widest_start_the_provider_takes(self):
        _, asked, _ = self._asked({"end_time": 2_000_000})
        assert asked[0]["start"] == 2_000_000 - 15 * 86400

    def test_the_whole_life_is_read_in_buckets_that_reach_the_first_day(self):
        # At 2 hours "max" silently began 30 days ago; at 12 hours it has the market's first day.
        _, asked, _ = self._asked({})
        assert asked[0] == {"token_id": "t1", "interval": "max", "bucket_seconds": 43200}

    def test_a_preset_is_never_asked_finer_than_the_provider_allows(self):
        assert self._asked({"interval": "1m", "fidelity": 1})[1][0]["bucket_seconds"] == 600
        assert self._asked({"interval": "1w", "fidelity": 1})[1][0]["bucket_seconds"] == 300
        assert self._asked({"interval": "1d", "fidelity": 1})[1][0]["bucket_seconds"] == 60

    def test_an_old_window_kept_only_in_coarser_points_is_read_again_without_a_size(self):
        coarse = {"data": [{"timestamp": 500, "price": 0.3, "resolution_seconds": 43200}]}
        result, asked, _ = self._asked({"start_time": 100, "end_time": 1000, "fidelity": 1}, {"data": []}, coarse)
        assert "bucket_seconds" not in asked[1]
        assert result["data"]["history"] == [{"t": 500, "p": 0.3}]


class TestPolymarketPriceAsOf:
    def test_a_past_price_is_the_last_one_at_or_before_the_time(self):
        with patch(
            "sports_skills.polymarket._connector._data_request",
            return_value={"data": [{"timestamp": 990, "price": 0.445, "resolution_seconds": 0}]},
        ) as read:
            result = get_market_price({"params": {"venue": "polymarket", "token_id": "t1", "at_time": 1000}})
        read.assert_called_once_with("/v2/prices-history", params={"token_id": "t1", "as_of": 1000}, ttl=60)
        assert result["data"]["yes"] == {"price": 0.445, "at_time": 990}


# ============================================================
# polymarket.get_event_details slug lookup
# ============================================================


class TestGetEventDetailsSlug:
    @patch("sports_skills.polymarket._connector._gamma_request")
    def test_slug_resolved_via_query_param(self, mock_gamma):
        # Gamma resolves slugs only via ?slug= (the path segment must be
        # a numeric id); the response is a list.
        mock_gamma.return_value = [
            {
                "id": "400",
                "slug": "fifwc-jor-arg-2026-06-27",
                "title": "Jordan vs. Argentina",
                "markets": [],
            }
        ]
        from sports_skills.polymarket._connector import get_event_details

        result = get_event_details({"params": {"slug": "fifwc-jor-arg-2026-06-27"}})

        assert result["status"] is True
        assert result["data"]["slug"] == "fifwc-jor-arg-2026-06-27"
        call = mock_gamma.call_args
        assert call.args[0] == "/events"
        assert call.kwargs["params"] == {"slug": "fifwc-jor-arg-2026-06-27"}

    @patch("sports_skills.polymarket._connector._gamma_request")
    def test_slug_not_found(self, mock_gamma):
        mock_gamma.return_value = []
        from sports_skills.polymarket._connector import get_event_details

        result = get_event_details({"params": {"slug": "no-such-event"}})

        assert result["status"] is False


@patch("sports_skills.polymarket")
@patch("sports_skills.markets._connector._kalshi_game_listing")
def test_five_venue_identity_does_not_claim_price_or_settlement(kalshi, poly, monkeypatch):
    """The free matching path must not convert a listing into a paid price claim."""
    kalshi.return_value = _KALSHI_EVENTS["data"]["events"]
    poly.get_sports_events.return_value = _POLY_EVENTS
    for venue in ("novig", "prophetx", "gemini"):
        listing = {"event_id": venue + "-1", "title": "Mets vs Padres", "start_time": "2026-06-07T02:10:00Z"}
        monkeypatch.setattr(
            f"sports_skills.markets._connector._list_{venue}_games",
            lambda _sport, match=listing: [match],
        )
    data = match_markets({"params": {"sport": "mlb"}})["data"]
    game, = [row for row in data["matches"] if row["kalshi"]["event_ticker"].endswith("NYMSD")]
    assert game["polymarket"]["slug"] == "mlb-nym-sd-2026-06-06"
    for venue in ("novig", "prophetx", "gemini"):
        assert game[venue]["event_id"] == venue + "-1"
    assert not {"billable", "execution_guaranteed", "reference_prices", "settlement_equivalent"}.intersection(game)
