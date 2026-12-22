"""scan_ev, scan_arbitrage and smart_money over one recorded NBA game (no network).

Fixture: tests/fixtures/markets_scans/nba_det_ind_2026-12-13.json, recorded live
on 2026-12-13 from ESPN, Kalshi (event, order books, trades), Polymarket (search,
CLOB books), Kalshi's KXNBAGAME series fee fields and the Polymarket Data API v2 trade feed. Books and trades are
trimmed; the arbitrage and block-trade cases change one value and say so.
"""

import copy
import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import pytest

from sports_skills.markets._connector import scan_arbitrage, scan_ev, smart_money

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "markets_scans" / "nba_det_ind_2026-12-13.json").read_text())
HOME = "KXNBAGAME-26DEC13DETIND-IND"
AWAY = "KXNBAGAME-26DEC13DETIND-DET"
POLY_HOME, POLY_AWAY = (
    next(o["token_id"] for o in FIXTURE["polymarket_markets"][0]["outcomes"] if o["outcome"] == team)
    for team in ("Pacers", "Pistons")
)


def _run(fn, params, fx=FIXTURE, batch=True):
    def kalshi_request(endpoint, params=None, ttl=120):
        assert endpoint == "/markets/orderbooks"
        if not batch:
            return {"error": True, "status_code": 503, "message": "HTTP 503 from kalshi"}
        return {"orderbooks": [{"ticker": t, "orderbook_fp": fx["books"][t]} for t in params["tickers"]]}

    def kalshi_book(ticker, depth=None):
        _run.single_books.append(ticker)
        return {"status": True, "data": {"ticker": ticker, "orderbook": fx["books"][ticker]}}

    def kalshi_trades(ticker=None, limit=100, cursor=None, **_):
        if ticker not in fx["kalshi_trades"]:
            return {"status": False, "message": "HTTP 429 from api.elections.kalshi.com: too many requests"}
        return {"status": True, "data": {"trades": fx["kalshi_trades"][ticker], "cursor": ""}}

    def poly_book(token_id):
        _run.single_books.append(token_id)
        return {"status": True, "data": fx["books"][token_id]}

    def poly_books(token_ids, read_at=None):
        return {t: fx["books"][t] for t in token_ids} if batch else {}

    def kalshi_series(series_ticker):
        series = fx.get("kalshi_series")
        return {"status": True, "data": series} if series else {"status": False, "message": "HTTP 503"}

    _run.single_books = []
    with ExitStack() as stack:
        target = "sports_skills.markets._connector."
        _run.schedule = stack.enter_context(patch(target + "_fetch_schedule", return_value=[copy.deepcopy(fx["game"])]))
        stack.enter_context(patch(target + "_search_kalshi_game", return_value=fx["kalshi_events"]))
        stack.enter_context(patch(target + "_search_polymarket", return_value=fx["polymarket_markets"]))
        stack.enter_context(patch("sports_skills.kalshi._connector._request", side_effect=kalshi_request))
        stack.enter_context(patch("sports_skills.kalshi.get_market_orderbook", side_effect=kalshi_book))
        stack.enter_context(patch("sports_skills.kalshi.get_trades", side_effect=kalshi_trades))
        stack.enter_context(patch("sports_skills.kalshi.get_series", side_effect=kalshi_series))
        stack.enter_context(patch("sports_skills.polymarket.get_order_book", side_effect=poly_book))
        stack.enter_context(
            patch("sports_skills.polymarket._connector.market_orderbooks", side_effect=poly_books, create=True)
        )
        stack.enter_context(
            patch("sports_skills.polymarket._connector._gamma_request", return_value=fx["gamma_market"])
        )
        stack.enter_context(
            patch("sports_skills.polymarket._connector._data_request", return_value=fx["polymarket_trades"])
        )
        return fn({"params": params})


class TestScanEv:
    def test_the_slates_books_are_read_together(self):
        """A college night has some 250 books at each venue. One at a time, Kalshi's took 8 of the scan's 12 seconds,
        and Polymarket's 9 on a small server, most of it loading certificates again for every request."""
        free = {"sport": "nba", "min_edge": 0, "fee_per_contract": 0}  # Kalshi's fee erases its edge in this game
        together = _run(scan_ev, free)["data"]["opportunities"]
        assert _run.single_books == []
        one_by_one = _run(scan_ev, free, batch=False)["data"]["opportunities"]
        assert sorted(_run.single_books) == sorted([HOME, AWAY, POLY_HOME, POLY_AWAY])
        keep = ("venue", "side", "identifier", "ask", "depth", "edge")
        assert [[row[k] for k in keep] for row in together] == [[row[k] for k in keep] for row in one_by_one]
        assert "kalshi" in {row["venue"] for row in together}

    def test_without_a_fee_each_venue_is_charged_its_published_taker_fee(self):
        result = _run(scan_ev, {"sport": "nba", "min_edge": 0})
        assert result["status"] is True
        rows = result["data"]["opportunities"]
        # DraftKings -103/-115 de-vigs to IND 0.48681; both venues ask 0.47 for IND (gross edge 0.01681).
        # Kalshi fee at 0.47: ceil_centicent(0.07 x 0.47 x 0.53) = 0.0175 > 0.01681, so Kalshi drops out.
        # Polymarket Sports fee: 0.05 x 0.47 x 0.53 = 0.01246, net edge 0.00435.
        assert [(r["venue"], r["identifier"]) for r in rows] == [("polymarket", POLY_HOME)]
        row = rows[0]
        assert row["team"] == "Indiana Pacers" and row["ask"] == 0.47
        assert row["fee_per_contract"] == pytest.approx(0.01246, abs=1e-6)
        assert row["cost"] == pytest.approx(0.48246, abs=1e-6)
        assert row["edge"] == 0.004
        assert "docs.polymarket.com/trading/fees" in row["fee_source"]
        assert "not betting" in result["data"]["disclaimer"]

    def test_unverifiable_kalshi_fee_leaves_kalshi_out_with_a_warning(self):
        fx = copy.deepcopy(FIXTURE)
        del fx["kalshi_series"]  # the series lookup fails
        result = _run(scan_ev, {"sport": "nba"}, fx)
        assert all(r["venue"] != "kalshi" for r in result["data"]["opportunities"])
        assert any("Kalshi left out" in w for w in result["data"]["warnings"])

    def test_default_min_edge_drops_a_net_edge_under_one_point(self):
        result = _run(scan_ev, {"sport": "nba"})
        assert result["data"]["min_edge"] == 0.01
        assert result["data"]["opportunities"] == []  # Polymarket IND nets 0.00435

    def test_an_edge_shown_as_one_point_counts_as_one_point(self):
        """A net edge of 0.0099 was left out for being under 0.01, then named as the closest side "at 0.01"."""
        data = _run(scan_ev, {"sport": "nba", "fee_per_contract": 0.00691})["data"]
        assert {row["edge"] for row in data["opportunities"]} == {0.01}

    def test_the_message_says_how_far_below_the_fair_price_was_asked_for(self):
        """ "0 sides priced below fair" sat beside a side that was 0.4 points below, and an answer said both."""
        wanted = "0 side(s) priced at least 1 point(s) below ESPN's fair probability after fees"
        for sport in ("nba", "all"):
            result = _run(scan_ev, {"sport": sport})
            assert result["data"]["closest"][0]["edge"] == 0.004
            assert result["message"].startswith(wanted)

    def test_names_the_side_closest_to_a_fair_price_when_no_side_clears(self):
        """An empty list sent the reader through seven more lookups to find a pick."""
        data = _run(scan_ev, {"sport": "nba"})["data"]
        assert data["opportunities"] == [] and len(data["closest"]) == 1  # one side per game
        row = data["closest"][0]
        assert row["team"] == "Indiana Pacers" and row["venue"] == "polymarket"
        assert (row["fair_prob"], row["edge"], row["ev_per_dollar"]) == (0.487, 0.004, 0.009)
        assert row["quote_age_seconds"] >= 0
        dearer = _run(scan_ev, {"sport": "nba", "fee_per_contract": 0.02})["data"]["closest"][0]
        assert dearer["edge"] < 0 and dearer["ev_per_dollar"] < 0

    def test_a_scan_with_a_value_side_or_no_priced_game_has_no_closest(self):
        assert _run(scan_ev, {"sport": "nba", "min_edge": 0})["data"]["closest"] == []
        fx = copy.deepcopy(FIXTURE)
        fx["game"]["status"] = "live"
        assert _run(scan_ev, {"sport": "nba"}, fx)["data"]["closest"] == []

    def test_a_named_team_gets_both_sides_of_its_game_at_the_best_price(self):
        """ "Is there value on the Bills?" got the league's closest side and no word on Buffalo."""
        for query in ("Pacers", "indiana pacers", "IND", "Indy Pacers"):
            data = _run(scan_ev, {"sport": "nba", "query": query})["data"]
            assert [row["team"] for row in data["closest"]] == ["Indiana Pacers", "Detroit Pistons"], query
        assert len(_run(scan_ev, {"sport": "nba", "query": "Pistons"})["data"]["closest"]) == 2
        value = _run(scan_ev, {"sport": "nba", "query": "Pacers", "min_edge": 0})["data"]
        assert value["opportunities"] and len(value["closest"]) == 2

    def test_a_polymarket_side_names_its_market_and_what_the_other_side_costs(self):
        """A value pick at a Polymarket price came with a token only: no link, and nothing to show its price with."""
        rows = _run(scan_ev, {"sport": "nba", "query": "Pacers"})["data"]["closest"]
        market = FIXTURE["polymarket_markets"][0]
        asks = {token: min(a["price"] for a in FIXTURE["books"][token]["asks"]) for token in (POLY_HOME, POLY_AWAY)}
        polymarket = _run(scan_ev, {"sport": "nba", "min_edge": 0, "fee_per_contract": 0})["data"]["opportunities"]
        polymarket = [row for row in rows + polymarket if row["venue"] == "polymarket"]
        assert polymarket
        for row in polymarket:
            other = POLY_AWAY if row["side"] == "home" else POLY_HOME
            assert (row["market_id"], row["slug"], row["other_ask"]) == (market["market_id"], market["slug"], asks[other])

    def test_a_polymarket_side_without_the_other_sides_ask_leaves_it_out(self):
        fx = copy.deepcopy(FIXTURE)
        fx["books"][POLY_AWAY]["asks"] = []
        rows = _run(scan_ev, {"sport": "nba", "min_edge": 0, "fee_per_contract": 0}, fx)["data"]
        rows = [row for row in rows["opportunities"] + rows["closest"] if row["venue"] == "polymarket"]
        assert rows and all("other_ask" not in row for row in rows)

    @staticmethod
    def _asks(kalshi, polymarket):
        """The recorded game with Indiana (a 48.7% fair chance) for sale at these prices."""
        fx = copy.deepcopy(FIXTURE)
        fx["books"][HOME]["no_dollars"] = [[f"{1 - kalshi:.4f}", "900.00"]]
        fx["books"][POLY_HOME]["asks"] = [{"price": polymarket, "size": 900.0}]
        return fx

    def test_a_line_both_venues_left_behind_is_no_value(self):
        """The Warriors fell from 59 to 49 cents on news; the bookmaker's line took minutes, and a scan sold 7 points."""
        fx = self._asks(0.42, 0.43)
        data = _run(scan_ev, {"sport": "nba"}, fx)["data"]
        assert data["opportunities"] == [] and data["closest"] == []
        (left_out,) = data["skipped"]
        assert left_out["reason"].startswith("both venues sell Indiana Pacers far under the bookmaker's fair chance")
        named = _run(scan_ev, {"sport": "nba", "query": "Pacers"}, fx)["data"]
        assert named["opportunities"] == []
        assert [row["team"] for row in named["closest"]] == ["Indiana Pacers", "Detroit Pistons"]
        assert all("has not caught up" in row["line_behind"] for row in named["closest"])

    @pytest.mark.parametrize("asks", [(0.42, 0.46), (0.45, 0.45)])
    def test_one_cheap_venue_or_a_small_gap_is_still_value(self, asks):
        data = _run(scan_ev, {"sport": "nba"}, self._asks(*asks))["data"]
        assert data["opportunities"] and all("line_behind" not in row for row in data["opportunities"])

    def test_a_longshot_is_not_listed_as_value(self):
        """Every 1 to 4 cent team of a college night was "value": removing the margin in proportion overstates them."""
        fx = copy.deepcopy(FIXTURE)
        fx["game"]["espn_odds"]["moneyline"] = {"home": "+1400", "away": "-2500"}  # 6.5% fair
        fx["books"][POLY_HOME]["asks"][0]["price"] = 0.03
        slate = _run(scan_ev, {"sport": "nba"}, fx)["data"]
        assert slate["longshots_left_out"] == 2  # one per venue
        assert "Indiana Pacers" not in {row["team"] for row in slate["opportunities"] + slate["closest"]}
        asked = _run(scan_ev, {"sport": "nba", "query": "Pacers"}, fx)["data"]
        assert "Indiana Pacers" in {row["team"] for row in asked["closest"]}

    def test_all_sports_are_scanned_in_one_call(self):
        """ "Give me one good bet for tonight" ran seven scans, which slowed each other down to 18 seconds."""
        result = _run(scan_ev, {"sport": "all", "min_edge": 0})
        data = result["data"]
        assert {call.args[0] for call in _run.schedule.call_args_list} == {
            "nba",
            "nfl",
            "mlb",
            "nhl",
            "wnba",
            "cfb",
            "cbb",
        }
        assert data["games_priced"] == 7 and "7 pregame game(s)" in result["message"]  # every sport gets this game
        assert data["count"] == 1 and data["closest"] == []
        assert (data["opportunities"][0]["sport"], data["opportunities"][0]["team"]) == ("nba", "Indiana Pacers")
        none = _run(scan_ev, {"sport": "all"})["data"]
        assert none["opportunities"] == [] and none["closest"][0]["sport"] == "nba"

    @pytest.mark.parametrize("sport", ["nba", "all"])
    def test_a_scan_says_its_order_whose_odds_it_used_and_what_depth_counts(self, sport):
        """An answer that named the best side, the sportsbook and the depth was refused for all three."""
        result = _run(scan_ev, {"sport": sport, "min_edge": 0, "fee_per_contract": 0})
        edges = [row["edge"] for row in result["data"]["opportunities"]]
        assert len(edges) > 1 and edges == sorted(edges, reverse=True)
        assert result["message"].endswith("Listed by edge, largest first.")
        assert "sportsbook named in espn_line.provider" in result["data"]["fair_prob_method"]
        assert result["data"]["depth_basis"] == "contracts on offer at the ask"

    def test_the_default_minimum_edge_uses_the_shared_cache(self, monkeypatch):
        """A caller that spells out the default got a new scan every time."""
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
        for params in ({"sport": "nba", "min_edge": 0.01}, {"sport": "nba"}):
            _run(scan_ev, {**params, "date": "2026-12-13"})
        assert _run.schedule.call_count == 0

    def test_a_teams_name_is_matched_by_whole_words(self):
        from sports_skills.markets._connector import _games_of

        def game(home, away):
            return {
                "home": {"name": home, "abbreviation": home[:3].upper()},
                "away": {"name": away, "abbreviation": away[:3].upper()},
            }

        hornets, red, white = (
            game("Charlotte Hornets", "Utah Jazz"),
            game("Boston Red Sox", "New York Yankees"),
            game("Chicago White Sox", "Detroit Tigers"),
        )
        assert _games_of("Nets", [hornets]) == []
        assert _games_of("Red Sox", [red, white]) == [red] and _games_of("the ChiSox White Sox", [red, white]) == [
            red,
            white,
        ]
        # A last word two clubs share ("Sox") keeps only the club every word asked names.
        assert _games_of("the White Sox", [red, white], "mlb") == [white]
        assert _games_of("the Red Sox", [red, white], "mlb") == [red]
        assert _games_of("Chicago White Sox", [red], "mlb") == []
        assert _games_of("Utah", [hornets, {"home": {}, "away": {}}]) == [hornets]

    def test_a_named_team_without_a_game_or_a_bookmakers_line_is_said_so(self):
        none = _run(scan_ev, {"sport": "nba", "query": "Nets"})
        assert none["data"]["closest"] == [] and none["data"]["games_priced"] == 0
        assert none["message"] == "No game of Nets on this date. Look up the date of its next game and scan that date."
        fx = copy.deepcopy(FIXTURE)
        fx["game"]["espn_odds"] = None
        early = _run(scan_ev, {"sport": "nba", "query": "Pacers"}, fx)["data"]
        assert "no bookmaker's moneyline yet" in early["skipped"][0]["reason"]

    def test_fee_removes_an_edge_it_exceeds(self):
        result = _run(scan_ev, {"sport": "nba", "fee_per_contract": 0.02})
        assert result["data"]["opportunities"] == []
        assert result["data"]["games_priced"] == 1

    def test_game_under_way_is_not_priced_against_the_pregame_line(self):
        fx = copy.deepcopy(FIXTURE)
        fx["game"]["status"] = "live"
        result = _run(scan_ev, {"sport": "nba"}, fx)
        assert result["data"]["games_priced"] == 0 and result["data"]["opportunities"] == []

    def test_bad_inputs_are_refused(self):
        assert _run(scan_ev, {"sport": "nba", "fee_per_contract": -1})["status"] is False
        assert _run(scan_ev, {"sport": "nba", "min_edge": 1})["status"] is False

    def test_every_refusal_carries_the_disclaimer(self):
        refusals = [
            _run(scan_ev, {}),
            _run(scan_ev, {"sport": "epl"}),
            _run(scan_ev, {"sport": "nba", "min_edge": -1}),
            _run(scan_arbitrage, {"sport": "nba", "fee_per_contract": "x"}),
            _run(smart_money, {"sport": "nba", "min_usd": -5}),
            _run(smart_money, {"sport": "nba", "ticker": "nonsense"}),
            _run(smart_money, {"sport": "nba", "ticker": "KXNBAGAME-26DEC13LALBOS"}),
        ]
        for result in refusals:
            assert result["status"] is False
            assert "not betting" in result["data"]["disclaimer"], result["message"]
        assert _run(scan_ev, {"sport": "epl"})["status"] is False
        assert _run(scan_ev, {})["status"] is False


class TestScanArbitrage:
    def test_recorded_books_hold_no_arbitrage(self):
        result = _run(scan_arbitrage, {"sport": "nba"})
        # Cheapest IND 0.47 + cheapest DET 0.54 = 1.01.
        assert result["status"] is True and result["data"]["opportunities"] == []
        assert result["data"]["games_scanned"] == 1

    def test_cross_venue_pair_under_one_dollar_carries_the_settlement_warning(self):
        fx = copy.deepcopy(FIXTURE)
        # Modified: Polymarket DET best ask 0.54 -> 0.50. With published fees the cheapest legs are
        # Polymarket IND 0.47 + 0.01246 and Polymarket DET 0.50 + 0.0125 = 0.99496.
        fx["books"][POLY_AWAY]["asks"][0]["price"] = 0.50
        row = _run(scan_arbitrage, {"sport": "nba"}, fx)["data"]["opportunities"][0]
        assert [leg["venue"] for leg in row["legs"]] == ["polymarket", "polymarket"]
        assert row["legs"][1]["ask"] == 0.50
        assert row["total_cost"] == pytest.approx(0.99496) and row["margin"] == pytest.approx(0.00504)
        assert "not verified" in row["settlement_check"]
        assert row["quote_age_seconds"] >= 0 and row["max_cache_age_seconds"] in (15, 30)

        net = _run(scan_arbitrage, {"sport": "nba", "fee_per_contract": 0.02}, fx)["data"]["opportunities"]
        assert net == []  # 0.47 + 0.50 + 2 x 0.02 >= 1


class TestQuoteAge:
    def test_polymarket_quote_is_dated_by_its_book_timestamp(self):
        fx = copy.deepcopy(FIXTURE)
        fx["books"][POLY_HOME]["timestamp"] = "1797199200000"  # 2026-12-13T22:00:00Z
        rows = _run(scan_ev, {"sport": "nba", "min_edge": 0}, fx)["data"]["opportunities"]
        assert rows[0]["fetched_at"] == "2026-12-13T22:00:00+00:00"
        assert rows[0]["time_source"] == "venue book timestamp"
        assert rows[0]["quote_age_seconds"] > 0


class TestSmartMoney:
    def test_large_trades_are_summed_per_side(self):
        result = _run(smart_money, {"sport": "nba"})
        assert result["status"] is True
        game = result["data"]["games"][0]
        kalshi = game["venues"]["kalshi"]["sides"]
        # IND contract: YES 10000 @ 0.48 and YES 3529 @ 0.48 back IND; NO 9000 @ 0.53 backs DET.
        assert kalshi["home"]["trades"] == 2
        assert kalshi["home"]["volume_usd"] == pytest.approx(10000 * 0.48 + 3529 * 0.48, abs=0.01)
        # DET contract: three YES trades over $1,000 plus the NO taker above; the two small ones are dropped.
        assert kalshi["away"]["trades"] == 4
        assert kalshi["away"]["avg_price"] == pytest.approx(
            (3588.16 * 0.54 + 2100.69 * 0.53 + 3766.07 * 0.53 + 9000 * 0.53) / (3588.16 + 2100.69 + 3766.07 + 9000),
            abs=1e-4,
        )
        poly = game["venues"]["polymarket"]["sides"]
        assert poly["away"]["trades"] == 2 and poly["home"]["trades"] == 4
        assert poly["home"]["last_trade_at"]
        assert "not betting" in result["data"]["disclaimer"]

    def test_polymarket_sell_counts_for_the_other_side_at_the_complement(self):
        fx = copy.deepcopy(FIXTURE)
        # Modified: one SELL of 4000 Pacers tokens at 0.48 backs DET, paying 0.52 per share at risk.
        sell = copy.deepcopy(fx["polymarket_trades"]["data"][2])
        sell.update(side="SELL", token_id=POLY_HOME, size=4000.0, price=0.48, outcome="Pacers")
        fx["polymarket_trades"]["data"] = [sell]
        away = _run(smart_money, {"sport": "nba"}, fx)["data"]["games"][0]["venues"]["polymarket"]["sides"]["away"]
        assert away["trades"] == 1
        assert away["volume_usd"] == pytest.approx(4000 * 0.52) and away["avg_price"] == pytest.approx(0.52)

    def test_block_trade_counts_whatever_its_size(self):
        fx = copy.deepcopy(FIXTURE)
        # Modified: a 4-contract trade flagged as a block trade.
        fx["kalshi_trades"][HOME][-1]["is_block_trade"] = True
        sides = _run(smart_money, {"sport": "nba"}, fx)["data"]["games"][0]["venues"]["kalshi"]["sides"]
        assert sides["home"]["trades"] == 3 and sides["home"]["block_trades"] == 1

    def test_ticker_selects_its_game_and_reads_the_date_from_it(self):
        for ticker in ("KXNBAGAME-26DEC13DETIND", "nba-det-ind-2026-12-13", POLY_HOME):
            params = {"sport": "nba", "ticker": ticker}
            if ticker == POLY_HOME:
                params["date"] = "2026-12-13"  # a token id carries no date
            result = _run(smart_money, params)
            assert result["data"]["count"] == 1, ticker
            assert _run.schedule.call_args.args[1] == "2026-12-13"
        unknown = _run(smart_money, {"sport": "nba", "ticker": "KXNBAGAME-26DEC13LALBOS"})
        assert unknown["status"] is False and "identity-checked" in unknown["message"]

    def test_a_failed_contract_drops_that_venue_instead_of_showing_one_side(self):
        fx = copy.deepcopy(FIXTURE)
        del fx["kalshi_trades"][AWAY]  # the DET contract's trade fetch answers 429
        result = _run(smart_money, {"sport": "nba"}, fx)
        assert "kalshi" not in result["data"]["games"][0]["venues"]
        assert any("kalshi trades failed" in w for w in result["data"]["warnings"])


def test_a_scan_writes_numbers_a_person_would_say():
    """An answer copied "39.6715%" and "a 3.6715-point gap" from the scan."""
    rows = _run(scan_ev, {"sport": "nba", "min_edge": 0, "fee_per_contract": 0})["data"]["opportunities"]
    assert rows
    for row in rows:
        for key in ("fair_prob", "edge", "ev_per_dollar"):
            assert row[key] == round(row[key], 3), (key, row[key])
