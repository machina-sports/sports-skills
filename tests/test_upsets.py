"""markets.get_upsets: a day's finished games won by the underdog, by the last trade before the start.

ESPN and Kalshi are answered at their HTTP fetch, so the real scoreboard parsers, listing reads,
candle requests and caches all run.
"""

import json
import urllib.error
import urllib.parse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from sports_skills import _espn_base, markets
from sports_skills.cli import _REGISTRY
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

DAY = "2026-12-21"
EIGHT_PM = "2026-12-22T01:00Z"  # 8 PM Eastern on December 21
EIGHT_PM_TS = 1797901200
PATHS = {
    "basketball/nba": "nba",
    "basketball/mens-college-basketball": "cbb",
    "hockey/nhl": "nhl",
    "baseball/mlb": "mlb",
    "football/nfl": "nfl",
    "football/college-football": "cfb",
    "basketball/wnba": "wnba",
}
SERIES = {"nba": "KXNBAGAME", "cbb": "KXNCAAMBGAME", "nhl": "KXNHLGAME", "mlb": "KXMLBGAME", "nfl": "KXNFLGAME"}


def ts(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def team(abbr, name=None, score="0", winner=False, location=None, missing_score=False, short=None):
    out = {"team": {"displayName": name or abbr, "abbreviation": abbr, "id": abbr}, "winner": winner}
    if location:
        out["team"]["location"] = location
    if short:
        out["team"]["shortDisplayName"] = short
    if not missing_score:
        out["score"] = score
    return out


def game(away, home, start=EIGHT_PM, status="FINAL", winner="away", neutral=False):
    """away/home: (abbr, name, score[, location[, short name]]); winner: 'away', 'home' or None (ESPN's flag)."""
    sides = []
    for side, row in (("home", home), ("away", away)):
        abbr, name, score, *where = row
        where = [*where, None, None]
        entry = team(abbr, name, score, winner == side, where[0], score is None, where[1])
        sides.append({**entry, "homeAway": side})
    competition = {"date": start, "status": {"type": {"name": "STATUS_" + status}}, "competitors": sides}
    return {"name": f"{away[1]} at {home[1]}", "competitions": [{**competition, "neutralSite": neutral}]}


def listing(ticker, sides, result_yes, closed="2026-12-22T04:00Z", labels=None):
    """One settled game listing: a market per side, as /markets lists them."""
    return [
        {
            "ticker": f"{ticker}-{side}",
            "event_ticker": ticker,
            "title": f"{(labels or dict.fromkeys(sides))[side] or side} wins",
            "yes_sub_title": (labels or dict.fromkeys(sides))[side] or side,
            "result": "yes" if side == result_yes else "no",
            "close_time": closed,
        }
        for side in sides
    ]


class Feeds:
    """ESPN scoreboards and Kalshi's settled listings and trades, answered at the HTTP fetch."""

    def __init__(self):
        self.games = {}  # sport -> ESPN events
        self.markets = {}  # series -> settled markets
        self.trades = {}  # ticker -> [(ts, price)]
        self.sent = []
        self.espn_down = set()
        self.by_day = None  # "YYYYMMDD" -> ESPN events, when the days differ
        self.days_down = set()
        self.listing = lambda series, query: None  # an override: (bytes, err) or None
        self.candles_down = False

    def espn(self, url, *args, **kwargs):
        path = urllib.parse.urlsplit(url).path
        sport = next((s for p, s in PATHS.items() if f"/{p}/" in path), None)
        self.sent.append(("espn", sport))
        if sport in self.espn_down:
            return None, {"error": True, "message": "HTTP 503 from ESPN"}
        day = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)).get("dates")
        if day in self.days_down:
            return None, {"error": True, "message": "HTTP 503 from ESPN"}
        games = self.games.get(sport, []) if self.by_day is None else self.by_day.get(day, [])
        events = [dict(event, id=f"{sport}{i}") for i, event in enumerate(games)]
        return json.dumps({"events": events}).encode(), None

    def kalshi(self, url):
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        self.sent.append(("kalshi", parts.path.rsplit("/", 1)[-1], query))
        if parts.path.endswith("/markets/candlesticks"):
            return self._candles(query)
        assert parts.path.endswith("/markets"), url
        override = self.listing(query["series_ticker"], query)
        if override is not None:
            return override
        rows = [
            m
            for m in self.markets.get(query["series_ticker"], [])
            if query.get("status") == "settled"
            and int(query["min_close_ts"]) <= ts(m["close_time"]) <= int(query["max_close_ts"])
        ]
        return json.dumps({"markets": rows, "cursor": ""}).encode(), None

    def _candles(self, query):
        if self.candles_down:
            return None, {"error": True, "status_code": 503, "message": "HTTP 503 from Kalshi"}
        start, end, period = int(query["start_ts"]), int(query["end_ts"]), int(query["period_interval"]) * 60
        tickers = query["market_tickers"].split(",")
        count = len(tickers) * ((end - start) // period + 1)
        if count > connector._KALSHI_CANDLE_CAP:
            return None, {"error": True, "status_code": 400, "message": f"HTTP 400: {count} candlesticks"}
        out = []
        for ticker in tickers:
            candles = []
            first = start + (-start) % period  # the first period end at or after start_ts
            for close in range(first, end + period, period):  # Kalshi also sends the period under way
                traded = [(t, p) for t, p in self.trades.get(ticker, []) if close - period < t <= close]
                price = {"close_dollars": f"{traded[-1][1]:.4f}"} if traded else {"previous_dollars": "0.5000"}
                candles.append({"end_period_ts": close, "price": price})
            out.append({"market_ticker": ticker, "candlesticks": candles})
        return json.dumps({"markets": out}).encode(), None

    def kalshi_sent(self, kind=None):
        return [s for s in self.sent if s[0] == "kalshi" and (kind is None or s[1] == kind)]


@pytest.fixture
def feeds(monkeypatch):
    feeds = Feeds()
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(kalshi, "_http_fetch", feeds.kalshi)
    monkeypatch.setattr(_espn_base, "_http_fetch", feeds.espn)
    return feeds


def night(feeds):
    """Charlotte (20c) and Phoenix (40c) won as underdogs, Boston (80c) as the favorite."""
    feeds.games["nba"] = [
        game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99")),
        game(("PHI", "Philadelphia 76ers", "96"), ("CHA", "Charlotte Hornets", "107"), winner="home"),
        game(("MIA", "Miami Heat", "90"), ("BOS", "Boston Celtics", "120"), winner="home"),
    ]
    feeds.markets["KXNBAGAME"] = [
        *listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX"),
        *listing("KXNBAGAME-26DEC21PHICHA", ("PHI", "CHA"), "CHA"),
        *listing("KXNBAGAME-26DEC21MIABOS", ("MIA", "BOS"), "BOS"),
    ]
    for ticker, price in (("PHXMIN-PHX", 0.40), ("PHICHA-CHA", 0.20), ("MIABOS-BOS", 0.80)):
        # An earlier price, the last one before the start, and one from the game.
        feeds.trades[f"KXNBAGAME-26DEC21{ticker}"] = [
            (EIGHT_PM_TS - 7200, 0.5),
            (EIGHT_PM_TS - 300, price),
            (EIGHT_PM_TS + 60, 0.99),
        ]
    return feeds


def code(i, letter):
    """A team code of letters only, as tickers carry them: AAA, AAB, ..."""
    return letter + chr(65 + i // 26 % 26) + chr(65 + i % 26)


def upsets(result):
    return [(u["winner"], u["winner_chance_before"]) for u in result["data"]["upsets"]]


def test_the_biggest_upset_comes_first_with_its_exact_price_and_its_time(feeds):
    night(feeds)
    result = markets.get_upsets(date=DAY)
    assert result["status"] is True
    assert result["data"]["upsets"][0] == {
        "sport": "nba",
        "winner": "Charlotte Hornets",
        "loser": "Philadelphia 76ers",
        "score": "107-96",
        "winner_chance_before": 20,
        "winner_price": 0.2,
        "price_time": "2026-12-22T00:55Z",
        "start_time": EIGHT_PM,
        "ticker": "KXNBAGAME-26DEC21PHICHA-CHA",
    }
    assert upsets(result) == [("Charlotte Hornets", 20), ("Phoenix Suns", 40)]
    data = result["data"]
    assert (data["finished_games"], data["games_with_a_price"], data["total_upsets"]) == (3, 3, 2)
    assert "2 of 3" in result["message"] and "showing" not in result["message"]
    assert connector._cacheable_odds(result)


def test_a_complete_night_costs_one_listing_and_one_candle_request_per_league(feeds):
    night(feeds)
    markets.get_upsets(sport="nba", date=DAY)
    assert [s[1] for s in feeds.kalshi_sent()] == ["markets", "candlesticks"]
    (listing_query,) = [s[2] for s in feeds.kalshi_sent("markets")]
    midnight = int(datetime(2026, 12, 21, tzinfo=ZoneInfo("America/New_York")).timestamp())
    # Settled listings of the day only: closed from its midnight to noon the next day, Eastern.
    assert listing_query["status"] == "settled"
    assert (int(listing_query["min_close_ts"]), int(listing_query["max_close_ts"])) == (midnight, midnight + 36 * 3600)
    (candles,) = [s[2] for s in feeds.kalshi_sent("candlesticks")]
    assert sorted(t.rsplit("-", 1)[1] for t in candles["market_tickers"].split(",")) == ["BOS", "CHA", "PHX"]
    assert int(candles["end_ts"]) == EIGHT_PM_TS and candles["period_interval"] == "1"


def test_a_listing_closed_outside_the_day_is_not_this_day_s(feeds):
    night(feeds)
    for market in feeds.markets["KXNBAGAME"]:
        if "PHICHA" in market["ticker"]:
            market["close_time"] = "2026-12-23T18:00Z"  # outside the window: never listed for this day
    result = markets.get_upsets(sport="nba", date=DAY)
    assert upsets(result) == [("Phoenix Suns", 40)]
    assert {r["game"]: r["reason"] for r in result["data"]["without_a_price"]} == {
        "Philadelphia 76ers at Charlotte Hornets": "no settled Kalshi listing is this game (2026-12-21)"
    }


def test_a_settled_next_day_rematch_never_prices_the_first_game(feeds):
    # Boston won at the Rangers on December 21 as the 70c favorite; the teams met again on the 22nd.
    feeds.games["nhl"] = [game(("BOS", "Boston Bruins", "4"), ("NYR", "New York Rangers", "2"), "2026-12-22T00:00Z")]
    feeds.markets["KXNHLGAME"] = [
        *listing("KXNHLGAME-26DEC22BOSNYR", ("BOS", "NYR"), "BOS", closed="2026-12-22T20:00Z"),
        *listing("KXNHLGAME-26DEC21BOSNYR", ("BOS", "NYR"), "BOS"),
    ]
    feeds.trades["KXNHLGAME-26DEC22BOSNYR-BOS"] = [(ts("2026-12-21T23:00Z"), 0.20)]
    feeds.trades["KXNHLGAME-26DEC21BOSNYR-BOS"] = [(ts("2026-12-21T23:00Z"), 0.70)]
    result = markets.get_upsets(sport="nhl", date=DAY)
    assert result["data"]["upsets"] == [] and result["data"]["games_with_a_price"] == 1


def test_an_8pm_game_is_not_priced_from_the_next_utc_day_s_listing(feeds):
    night(feeds)
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC22PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC22PHXMIN-PHX"] = [(EIGHT_PM_TS - 60, 0.10)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["upsets"] == [] and result["data"]["games_with_a_price"] == 0
    assert [r["reason"] for r in result["data"]["without_a_price"]] == [
        "no settled Kalshi listing is this game (2026-12-21)"
    ] * 3
    assert feeds.kalshi_sent("candlesticks") == []


@pytest.mark.parametrize("order", [1, -1])
def test_each_game_of_a_doubleheader_is_priced_from_its_own_listing(feeds, order):
    first, second = "2026-12-21T18:05Z", "2026-12-22T00:05Z"  # 1:05 and 7:05 PM Eastern
    feeds.games["mlb"] = [
        game(("NYY", "New York Yankees", "5"), ("BOS", "Boston Red Sox", "1"), first),
        game(("NYY", "New York Yankees", "0"), ("BOS", "Boston Red Sox", "3"), second, winner="home"),
    ]
    feeds.markets["KXMLBGAME"] = [
        *listing("KXMLBGAME-26DEC211305NYYBOS", ("NYY", "BOS"), "NYY"),
        *listing("KXMLBGAME-26DEC211905NYYBOS", ("NYY", "BOS"), "BOS"),
    ][::order]
    feeds.trades.update(
        {
            "KXMLBGAME-26DEC211305NYYBOS-NYY": [(ts(first) - 60, 0.70)],
            "KXMLBGAME-26DEC211905NYYBOS-NYY": [(ts(first) - 60, 0.30)],
            "KXMLBGAME-26DEC211905NYYBOS-BOS": [(ts(second) - 60, 0.45)],
            "KXMLBGAME-26DEC211305NYYBOS-BOS": [(ts(second) - 60, 0.90)],
        }
    )
    result = markets.get_upsets(sport="mlb", date=DAY)
    assert [(u["ticker"], u["winner_chance_before"]) for u in result["data"]["upsets"]] == [
        ("KXMLBGAME-26DEC211905NYYBOS-BOS", 45)
    ]
    assert result["data"]["games_with_a_price"] == 2


def test_two_listings_that_both_fit_a_game_price_neither(feeds):
    night(feeds)
    feeds.games["nba"] = feeds.games["nba"][:1]
    # The same game, listed once by day and once by its 8 PM start.
    feeds.markets["KXNBAGAME"] += listing("KXNBAGAME-26DEC212000PHXMIN", ("PHX", "MIN"), "PHX")
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["games_with_a_price"] == 0
    assert result["data"]["without_a_price"][0]["reason"] == "more than one Kalshi listing fits this game"


def test_a_market_settled_the_other_way_is_not_the_winner_s(feeds):
    night(feeds)
    for market in feeds.markets["KXNBAGAME"]:
        if "PHICHA" in market["ticker"]:
            market["result"] = "no"
    result = markets.get_upsets(sport="nba", date=DAY)
    assert upsets(result) == [("Phoenix Suns", 40)]
    assert "settled this game's winner market as 'no'" in result["data"]["without_a_price"][0]["reason"]


def _schools(feeds, away, home, kalshi_pair, kalshi_sides, labels, winner_code, price=0.30):
    feeds.games["cbb"] = [game(away, home, winner="home")]
    ticker = f"KXNCAAMBGAME-26DEC21{kalshi_pair}"
    feeds.markets["KXNCAAMBGAME"] = listing(ticker, kalshi_sides, winner_code, labels=labels)
    feeds.trades[f"{ticker}-{winner_code}"] = [(EIGHT_PM_TS - 60, price)]
    return markets.get_upsets(sport="cbb", date=DAY)


def test_a_school_the_exchange_writes_differently_is_found_by_its_name(feeds):
    # ESPN's MIZ is Kalshi's MIZZ.
    result = _schools(
        feeds,
        ("ILL", "Illinois Fighting Illini", "80", "Illinois"),
        ("MIZ", "Missouri Tigers", "84", "Missouri"),
        "ILLMIZZ",
        ("ILL", "MIZZ"),
        {"ILL": "Illinois", "MIZZ": "Missouri"},
        "MIZZ",
    )
    assert upsets(result) == [("Missouri Tigers", 30)]


@pytest.mark.parametrize(
    "away",
    [
        ("FAU", "Florida Atlantic Owls", "60", "Florida Atlantic"),
        ("FAU", "Florida Atlantic Owls", "60"),  # no school name from ESPN: a word that makes it another school
    ],
)
def test_a_school_is_not_another_school_whose_name_it_starts(feeds, away):
    result = _schools(
        feeds,
        away,
        ("OHIO", "Ohio Bobcats", "70", "Ohio"),
        "FLAOHIO",
        ("FLA", "OHIO"),
        {"FLA": "Florida", "OHIO": "Ohio"},
        "OHIO",
    )
    assert result["data"]["games_with_a_price"] == 0
    assert result["data"]["without_a_price"][0]["reason"].endswith("not used for it")


def test_a_price_is_the_last_trade_to_the_minute_before_the_start(feeds):
    # The real case: Brooklyn traded at 25c in the hour to 00:00Z and 24c in the minute before its 00:30Z start.
    start = "2026-12-22T00:30Z"
    feeds.games["nba"] = [
        game(("POR", "Portland Trail Blazers", "95"), ("BKN", "Brooklyn Nets", "112"), start, winner="home")
    ]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PORBKN", ("POR", "BKN"), "BKN")
    feeds.trades["KXNBAGAME-26DEC21PORBKN-BKN"] = [
        (ts(start) - 1900, 0.25),
        (ts(start), 0.24),  # in the minute that ends at the start
        (ts(start) + 1, 0.60),  # after it
    ]
    (upset,) = markets.get_upsets(sport="nba", date=DAY)["data"]["upsets"]
    assert (upset["winner_chance_before"], upset["price_time"]) == (24, "2026-12-22T00:30Z")


@pytest.mark.parametrize(
    "before, shown, at",
    [
        (3601, 33, "2026-12-22T00:00Z"),  # over an hour before: the hour it traded in
        (86399, 33, "2026-12-21T02:00Z"),  # under 24 hours before: still a price
    ],
)
def test_an_older_trade_is_read_by_the_hour_up_to_a_day(feeds, before, shown, at):
    night(feeds)
    feeds.games["nba"] = feeds.games["nba"][1:2]
    feeds.trades["KXNBAGAME-26DEC21PHICHA-CHA"] = [(EIGHT_PM_TS - before, 0.33), (EIGHT_PM_TS + 30, 0.9)]
    (upset,) = markets.get_upsets(sport="nba", date=DAY)["data"]["upsets"]
    assert (upset["winner_chance_before"], upset["price_time"]) == (shown, at)


@pytest.mark.parametrize("before", [86400, 86401, 90000])
def test_a_trade_a_day_or_more_before_the_start_is_no_price(feeds, before):
    night(feeds)
    feeds.games["nba"] = feeds.games["nba"][1:2]
    feeds.trades["KXNBAGAME-26DEC21PHICHA-CHA"] = [(EIGHT_PM_TS - before, 0.33), (EIGHT_PM_TS + 30, 0.2)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["upsets"] == [] and result["data"]["games_with_a_price"] == 0
    assert result["data"]["without_a_price"][0]["reason"] == "no Kalshi trade in the 24 hours before the start"


@pytest.mark.parametrize(
    "price, upset, shown",
    [(0.495, True, 49.5), (0.4999, True, 49.99), (0.5, False, None), (0.501, False, None), (0.0001, True, 0.01)],
)
def test_the_exact_price_decides_and_the_percent_keeps_its_side(feeds, price, upset, shown):
    night(feeds)
    feeds.games["nba"] = feeds.games["nba"][1:2]
    feeds.trades["KXNBAGAME-26DEC21PHICHA-CHA"] = [(EIGHT_PM_TS - 60, price)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert upsets(result) == ([("Charlotte Hornets", shown)] if upset else [])
    if upset:
        assert result["data"]["upsets"][0]["winner_price"] == price


def test_upsets_are_ordered_by_exact_price_not_name_or_rounded_cents(feeds):
    night(feeds)
    feeds.trades["KXNBAGAME-26DEC21PHICHA-CHA"] = [(EIGHT_PM_TS - 60, 0.314)]
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 60, 0.306)]
    assert upsets(markets.get_upsets(sport="nba", date=DAY)) == [("Phoenix Suns", 30.6), ("Charlotte Hornets", 31.4)]


def test_a_limit_shows_the_biggest_and_says_how_many_there_are(feeds):
    night(feeds)
    result = markets.get_upsets(sport="nba", date=DAY, limit=1)
    assert upsets(result) == [("Charlotte Hornets", 20)]
    assert result["data"]["total_upsets"] == 2 and "showing 1 of 2" in result["message"]
    many = markets.get_upsets(sport="nba", date=DAY, limit="5")
    assert len(many["data"]["upsets"]) == 2


@pytest.mark.parametrize("limit", [0, -1, "x", True, 1.5, "2.0"])
def test_a_bad_limit_is_refused(feeds, limit):
    result = markets.get_upsets(sport="nba", date=DAY, limit=limit)
    assert result["status"] is False and "Invalid limit" in result["message"]


def test_ten_are_shown_by_default(feeds):
    night(feeds)
    feeds.games["nba"] = []
    feeds.markets["KXNBAGAME"] = []
    for i in range(12):
        away, home = code(i, "A"), code(i, "H")
        feeds.games["nba"].append(game((away, f"Away {i:02d}", "10"), (home, f"Home {i:02d}", "5")))
        feeds.markets["KXNBAGAME"] += listing(f"KXNBAGAME-26DEC21{away}{home}", (away, home), away)
        feeds.trades[f"KXNBAGAME-26DEC21{away}{home}-{away}"] = [(EIGHT_PM_TS - 60, 0.10 + i / 100)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert len(result["data"]["upsets"]) == 10 and result["data"]["total_upsets"] == 12


def test_a_missing_score_is_not_a_zero_and_the_winner_is_espn_s(feeds):
    night(feeds)
    # Phoenix is ESPN's winner, but the loser's score never came: not 101-0.
    feeds.games["nba"][0] = game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", None))
    feeds.games["nba"][1] = game(("PHI", "Philadelphia 76ers", "96"), ("CHA", "Charlotte Hornets", "107"), winner=None)
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["upsets"] == []
    assert sorted(r["reason"] for r in result["data"]["without_a_price"]) == [
        "ESPN shows no final score",
        "ESPN's winner and final score disagree",
    ]


def test_a_tie_is_a_finished_game_with_no_upset(feeds):
    feeds.games["nfl"] = [game(("NYG", "New York Giants", "20"), ("DAL", "Dallas Cowboys", "20"), winner=None)]
    result = markets.get_upsets(sport="nfl", date=DAY)
    assert result["status"] is True and "No finished games" not in result["message"]
    assert result["data"]["finished_games"] == 1 and result["data"]["ties"] == ["New York Giants at Dallas Cowboys"]
    assert "1 ended tied" in result["message"]


def test_a_game_not_over_is_left_out(feeds):
    night(feeds)
    feeds.games["nba"][0]["competitions"][0]["status"]["type"]["name"] = "STATUS_IN_PROGRESS"
    feeds.games["nba"][2]["competitions"][0]["status"]["type"]["name"] = "STATUS_POSTPONED"
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["finished_games"] == 1 and upsets(result) == [("Charlotte Hornets", 20)]


def test_a_day_without_finished_games_says_so(feeds):
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is True and "No finished games" in result["message"]


def test_the_only_schedule_failing_is_a_failure(feeds):
    feeds.espn_down.add("nba")
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False and "could not be read" in result["message"]


def test_a_league_whose_schedule_failed_is_named_and_the_answer_is_not_kept(feeds):
    night(feeds)
    feeds.espn_down.add("nhl")
    result = markets.get_upsets(date=DAY)
    assert result["status"] is True and upsets(result) == [("Charlotte Hornets", 20), ("Phoenix Suns", 40)]
    assert {"sport": "nhl", "reason": "ESPN's schedule could not be read"} in result["data"]["incomplete"]
    assert "Incomplete for nhl" in result["message"]
    assert not connector._cacheable_odds(result)


def _endless(series, query):
    return json.dumps({"markets": [], "cursor": str(int(query.get("cursor") or 0) + 1)}).encode(), None


@pytest.mark.parametrize(
    "reply, gap",
    [
        (_endless, "KXNBAGAME stopped after 3 pages"),
        (
            lambda series, query: (json.dumps({"markets": [], "cursor": "same"}).encode(), None),
            "KXNBAGAME Kalshi repeated a page cursor",
        ),
        (
            lambda series, query: (None, {"error": True, "message": "HTTP 503 from Kalshi"}),
            "KXNBAGAME failed: HTTP 503 from Kalshi",
        ),
        (
            lambda series, query: (json.dumps({"cursor": ""}).encode(), None),
            "KXNBAGAME failed: Kalshi sent a page without a list of markets",
        ),
        (
            lambda series, query: (json.dumps({"markets": [None], "cursor": ""}).encode(), None),
            "KXNBAGAME failed: Kalshi sent a page without a list of markets",
        ),
    ],
)
def test_a_listing_not_read_whole_is_no_ranking_for_its_league(feeds, reply, gap):
    night(feeds)
    feeds.listing = lambda series, query: reply(series, query) if series == "KXNBAGAME" else None
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False and gap in result["message"]
    assert len(feeds.kalshi_sent("markets")) <= connector._UPSET_LISTING_PAGES
    assert feeds.kalshi_sent("candlesticks") == []


def test_one_league_s_listing_cut_leaves_the_others_ranked_and_says_so(feeds):
    night(feeds)
    feeds.games["nhl"] = [game(("BOS", "Boston Bruins", "4"), ("NYR", "New York Rangers", "2"), "2026-12-22T00:00Z")]
    feeds.listing = lambda series, query: _endless(series, query) if series == "KXNHLGAME" else None
    result = markets.get_upsets(date=DAY)
    assert result["status"] is True and upsets(result) == [("Charlotte Hornets", 20), ("Phoenix Suns", 40)]
    assert result["data"]["listing_gaps"] == {"cut": ["KXNHLGAME stopped after 3 pages"]}
    assert {"sport": "nhl", "reason": "KXNHLGAME stopped after 3 pages"} in result["data"]["incomplete"]
    assert [r["game"] for r in result["data"]["without_a_price"]] == ["Boston Bruins at New York Rangers"]
    assert result["message"].count("KXNHLGAME stopped after 3 pages") == 1
    assert "nhl: KXNHLGAME stopped after 3 pages" in result["data"]["warnings"]
    assert not connector._cacheable_odds(result)


def test_every_league_is_read(feeds):
    night(feeds)
    feeds.games["nhl"] = [game(("BOS", "Boston Bruins", "4"), ("NYR", "New York Rangers", "2"), "2026-12-22T00:00Z")]
    feeds.markets["KXNHLGAME"] = listing("KXNHLGAME-26DEC21BOSNYR", ("BOS", "NYR"), "BOS")
    feeds.trades["KXNHLGAME-26DEC21BOSNYR-BOS"] = [(ts("2026-12-21T23:59Z"), 0.10)]
    result = markets.get_upsets(date=DAY)
    assert upsets(result)[0] == ("Boston Bruins", 10)
    assert sorted(s[2]["series_ticker"] for s in feeds.kalshi_sent("markets")) == ["KXNBAGAME", "KXNHLGAME"]


def test_a_price_history_that_failed_is_a_failure_not_an_empty_ranking(feeds):
    night(feeds)
    feeds.candles_down = True
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False and "price history failed: HTTP 503 from Kalshi" in result["message"]


def test_a_failed_price_batch_leaves_its_games_unpriced_with_the_reason(feeds, monkeypatch):
    night(feeds)
    feeds.games["nhl"] = [game(("BOS", "Boston Bruins", "4"), ("NYR", "New York Rangers", "2"), "2026-12-21T17:00Z")]
    feeds.markets["KXNHLGAME"] = listing("KXNHLGAME-26DEC21BOSNYR", ("BOS", "NYR"), "BOS")
    monkeypatch.setattr(connector, "_KALSHI_CANDLE_CAP", 200)  # the noon game and the 8 PM ones: two requests
    real = feeds._candles
    feeds._candles = lambda q: (
        (None, {"error": True, "message": "HTTP 503"}) if "NYR" in q["market_tickers"] else real(q)
    )
    result = markets.get_upsets(date=DAY)
    assert upsets(result) == [("Charlotte Hornets", 20), ("Phoenix Suns", 40)]
    (row,) = result["data"]["without_a_price"]
    assert row == {
        "sport": "nhl",
        "game": "Boston Bruins at New York Rangers",
        "reason": "price history failed: HTTP 503",
    }
    assert result["data"]["listing_gaps"] == {"failed": ["price history failed: HTTP 503"]}
    assert "nhl: price history failed: HTTP 503" in result["data"]["warnings"]
    assert {"sport": "nhl", "reason": "price history failed: HTTP 503"} in result["data"]["incomplete"]
    assert "Incomplete for nhl (price history failed: HTTP 503)" in result["message"]
    assert not connector._cacheable_odds(result)


def test_a_slate_is_priced_in_requests_kalshi_accepts_within_the_call_budget(feeds):
    # 300 games, one every two minutes for 10 hours: every candle request stays under Kalshi's cap.
    feeds.games["cbb"], feeds.markets["KXNCAAMBGAME"] = [], []
    for i in range(300):
        start = datetime(2026, 12, 21, 17, tzinfo=ZoneInfo("UTC")) + timedelta(minutes=2 * i)
        away, home = code(i, "A"), code(i, "H")
        feeds.games["cbb"].append(
            game(
                (away, f"Away {i}", "60", f"Away {i}"),
                (home, f"Home {i}", "50", f"Home {i}"),
                start.strftime("%Y-%m-%dT%H:%MZ"),
            )
        )
        feeds.markets["KXNCAAMBGAME"] += listing(f"KXNCAAMBGAME-26DEC21{away}{home}", (away, home), away)
        feeds.trades[f"KXNCAAMBGAME-26DEC21{away}{home}-{away}"] = [(int(start.timestamp()) - 60, 0.4)]
    result = markets.get_upsets(sport="cbb", date=DAY)
    assert result["status"] is True and result["data"]["games_with_a_price"] == 300
    assert len(feeds.kalshi_sent()) <= kalshi._SEARCH_PAGE_BUDGET  # the bound on every call


def test_without_a_date_it_is_yesterday_in_the_east(feeds, monkeypatch):
    days = []
    monkeypatch.setattr(
        connector, "_fetch_all_schedules", lambda sports, date, unread=None: days.append(date) or ([], [])
    )
    for value in (None, ""):
        markets.get_upsets(sport="nba", **({} if value is None else {"date": value}))
    expected = (datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)).isoformat()
    assert days == [expected] * 2


@pytest.mark.parametrize(
    "date", [False, True, 0, 20261221, "20261221", "2026-12-21T23:50Z", "2026-02-30", "  ", "12/21/2026"]
)
def test_a_date_is_a_calendar_day(feeds, date):
    result = markets.get_upsets(sport="nba", date=date)
    assert result["status"] is False and result["message"] == f"Invalid date {date!r}. Use YYYY-MM-DD."


def two_days(feeds):
    """Sunday December 20: Buffalo won at 30c, Miami as the favorite. Monday: Denver won at 15c."""
    sunday, monday = "2026-12-20T18:00Z", "2026-12-22T01:00Z"
    feeds.by_day = {
        "20261220": [
            game(("BUF", "Buffalo Bills", "24"), ("KC", "Kansas City Chiefs", "20"), start=sunday),
            game(("NYJ", "New York Jets", "3"), ("MIA", "Miami Dolphins", "30"), start=sunday, winner="home"),
        ],
        "20261221": [game(("DEN", "Denver Broncos", "17"), ("LAC", "Los Angeles Chargers", "16"), start=monday)],
    }
    feeds.markets["KXNFLGAME"] = [
        *listing("KXNFLGAME-26DEC20BUFKC", ("BUF", "KC"), "BUF", closed="2026-12-20T21:30Z"),
        *listing("KXNFLGAME-26DEC20NYJMIA", ("NYJ", "MIA"), "MIA", closed="2026-12-20T21:30Z"),
        *listing("KXNFLGAME-26DEC21DENLAC", ("DEN", "LAC"), "DEN"),
    ]
    feeds.trades["KXNFLGAME-26DEC20BUFKC-BUF"] = [(ts(sunday) - 300, 0.30)]
    feeds.trades["KXNFLGAME-26DEC20NYJMIA-MIA"] = [(ts(sunday) - 300, 0.85)]
    feeds.trades["KXNFLGAME-26DEC21DENLAC-DEN"] = [(ts(monday) - 300, 0.15)]
    return feeds


def test_a_week_is_one_ranking_of_all_its_days(feeds):
    two_days(feeds)
    result = markets.get_upsets(sport="nfl", date=DAY, days=7)
    assert result["status"] is True
    assert upsets(result) == [("Denver Broncos", 15), ("Buffalo Bills", 30)]
    data = result["data"]
    assert (data["from_date"], data["date"], data["days"]) == ("2026-12-15", DAY, 7)
    assert (data["finished_games"], data["games_with_a_price"], data["total_upsets"]) == (3, 3, 2)
    assert "2 of 3 finished games with a price from 2026-12-15 to 2026-12-21" in result["message"]
    assert "incomplete" not in data and "warnings" not in data


def test_a_week_shows_its_biggest_and_counts_them_all(feeds):
    two_days(feeds)
    result = markets.get_upsets(sport="nfl", date=DAY, days="2", limit=1)
    assert upsets(result) == [("Denver Broncos", 15)]
    assert result["data"]["total_upsets"] == 2 and "showing 1 of 2" in result["message"]


def test_a_day_of_the_week_that_could_not_be_read_is_named(feeds):
    two_days(feeds)
    feeds.days_down = {"20261220"}
    result = markets.get_upsets(sport="nfl", date=DAY, days=2)
    assert result["status"] is True and upsets(result) == [("Denver Broncos", 15)]
    ((gap),) = result["data"]["incomplete"]
    assert (gap["sport"], gap["date"]) == ("nfl", "2026-12-20") and "could not be read" in gap["reason"]
    assert "Incomplete for nfl on 2026-12-20" in result["message"]


def test_a_week_with_no_day_read_is_a_failure(feeds):
    two_days(feeds)
    feeds.espn_down = {"nfl"}
    assert markets.get_upsets(sport="nfl", date=DAY, days=2)["status"] is False


def test_a_game_without_a_price_names_its_day(feeds):
    two_days(feeds)
    del feeds.trades["KXNFLGAME-26DEC20BUFKC-BUF"]
    ((row),) = markets.get_upsets(sport="nfl", date=DAY, days=2)["data"]["without_a_price"]
    assert (row["game"], row["date"]) == ("Buffalo Bills at Kansas City Chiefs", "2026-12-20")


@pytest.mark.parametrize("days", [0, 8, -1, 2.5, "week", True])
def test_days_is_one_to_seven(feeds, days):
    result = markets.get_upsets(sport="nfl", date=DAY, days=days)
    assert result["status"] is False and "days must be" in result["message"] and feeds.sent == []


def test_more_than_one_day_is_of_one_league(feeds):
    result = markets.get_upsets(date=DAY, days=7)
    assert result["status"] is False and "one sport" in result["message"] and feeds.sent == []


@pytest.mark.parametrize("days", [None, "", 1, "1"])
def test_one_day_is_the_answer_it_always_was(feeds, days):
    night(feeds)
    assert markets.get_upsets(sport="nba", date=DAY, days=days) == markets.get_upsets(sport="nba", date=DAY)


def test_a_sport_is_read_as_typed(feeds):
    night(feeds)
    assert upsets(markets.get_upsets(sport=" NBA ", date=DAY))[0] == ("Charlotte Hornets", 20)
    assert markets.get_upsets(sport="curling")["status"] is False


def test_a_complete_answer_is_kept_and_reused(feeds, monkeypatch):
    night(feeds)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    first = markets.get_upsets(sport="nba", date=DAY)
    sent = len(feeds.sent)
    assert markets.get_upsets(sport="nba", date=DAY) == first and len(feeds.sent) == sent


def test_the_command_line_and_the_first_line_name_it():
    assert _REGISTRY["markets"]["get_upsets"] == {"optional": ["sport", "date", "limit", "days"]}
    assert "Biggest upsets" in markets.get_upsets.__doc__.splitlines()[0]


def test_a_game_s_price_is_from_before_its_own_start_when_read_with_a_later_game(feeds):
    # One candle request for both games: the 8 PM game's trade after its start is not its price.
    night(feeds)
    late = "2026-12-22T03:00Z"
    feeds.games["nba"].append(game(("UTA", "Utah Jazz", "100"), ("LAL", "Los Angeles Lakers", "90"), late))
    feeds.markets["KXNBAGAME"] += listing("KXNBAGAME-26DEC21UTALAL", ("UTA", "LAL"), "UTA")
    feeds.trades["KXNBAGAME-26DEC21UTALAL-UTA"] = [(ts(late) - 600, 0.45)]
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 300, 0.40), (EIGHT_PM_TS + 30, 0.10)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert len(feeds.kalshi_sent("candlesticks")) == 1
    assert ("Phoenix Suns", 40) in upsets(result) and ("Utah Jazz", 45) in upsets(result)


def test_two_meetings_on_one_day_are_not_both_priced_from_one_undated_listing(feeds):
    night(feeds)
    feeds.games["nba"].append(
        game(("PHX", "Phoenix Suns", "90"), ("MIN", "Minnesota Timberwolves", "99"), "2026-12-22T03:00Z", winner="home")
    )
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]
    assert [r["reason"] for r in result["data"]["without_a_price"]] == [
        "no settled Kalshi listing is this game (2026-12-21)"
    ] * 2


# --- A neutral site: Kalshi may list the two teams the other way round. ---


def _neutral(feeds, neutral=True, result="DUKE", rematch=False, again=False):
    duke, ttu = (
        ("DUKE", "Duke Blue Devils", "75", "Duke", "Duke"),
        ("TTU", "Texas Tech Red Raiders", "70", "Texas Tech", "Texas Tech"),
    )
    feeds.games["cbb"] = [game(duke, ttu, neutral=neutral)]
    if rematch:  # the same two schools again that day, the other way round
        feeds.games["cbb"].append(game(ttu, duke, "2026-12-22T03:00Z", status="SCHEDULED", winner=None))
    if again:  # the same two schools again that day, the same way round
        feeds.games["cbb"].append(game(duke, ttu, "2026-12-22T03:00Z", status="SCHEDULED", winner=None, neutral=neutral))
    feeds.markets["KXNCAAMBGAME"] = listing(
        "KXNCAAMBGAME-26DEC21TTUDUKE", ("TTU", "DUKE"), result, labels={"TTU": "Texas Tech", "DUKE": "Duke"}
    )
    feeds.trades["KXNCAAMBGAME-26DEC21TTUDUKE-DUKE"] = [(EIGHT_PM_TS - 120, 0.41)]
    return markets.get_upsets(sport="cbb", date=DAY)


def test_a_neutral_site_game_listed_the_other_way_round_is_priced(feeds):
    assert upsets(_neutral(feeds)) == [("Duke Blue Devils", 41)]


@pytest.mark.parametrize(
    "kwargs, reason",
    [
        ({"neutral": False, "again": True}, "away then home; not used for it"),  # a home game met twice: which is unknown
        ({"again": True}, "matched more than one game of the day; not used for any of them"),  # at a neutral site too
        ({"rematch": True}, "matched more than one game of the day; not used for any of them"),  # which of the two it is: unknown
        ({"result": "TTU"}, "Kalshi settled this game's winner market as 'no', not yes"),
    ],
)
def test_the_other_order_is_read_only_for_one_proven_neutral_site_game(feeds, kwargs, reason):
    result = _neutral(feeds, **kwargs)
    assert result["data"]["upsets"] == [] and result["data"]["without_a_price"][0]["reason"].endswith(reason)


def test_a_pro_neutral_site_game_is_read_either_way_round_too(feeds):
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"), neutral=True)]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21MINPHX", ("MIN", "PHX"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21MINPHX-PHX"] = [(EIGHT_PM_TS - 60, 0.45)]
    assert upsets(markets.get_upsets(sport="nba", date=DAY)) == [("Phoenix Suns", 45)]


# --- School names: ESPN's location or short name, whole words, and no other school's. ---


@pytest.mark.parametrize(
    "label, location, short, slate, priced",
    [
        ("American", "American University", "American", [], True),
        ("American University", "American University", "American", [], True),
        ("Miami", "Miami (OH)", "Miami OH", [], False),
        ("Miami (OH)", "Miami (OH)", "Miami OH", [], True),
        ("Florida", "Florida Atlantic", "FAU", [], False),
        ("Central Connecticut St.", "Central Connecticut", "C Connecticut", [], False),  # not ESPN's name
        ("Miami", "Miami", "Miami", [("MIOH", "Miami (OH) RedHawks", "Miami", "Miami")], True),  # two Miamis, one playing UMass Lowell
    ],
)
def test_a_school_is_named_by_espn_s_location_or_short_name(feeds, label, location, short, slate, priced):
    feeds.games["cbb"] = [
        game(
            ("UML", "UMass Lowell River Hawks", "60", "UMass Lowell", "UMass Lowell"),
            ("XYZ", "Home Team", "70", location, short),
            winner="home",
        )
    ]
    for i, other in enumerate(slate):
        feeds.games["cbb"].append(
            game(
                (f"OP{chr(65 + i)}", "Opponent", "1", "Opponent", "Opponent"),
                (*other[:2], "2", *other[2:]),
                winner="home",
            )
        )
    feeds.markets["KXNCAAMBGAME"] = listing(
        "KXNCAAMBGAME-26DEC21MASSLAMER", ("MASSL", "AMER"), "AMER", labels={"MASSL": "UMass Lowell", "AMER": label}
    )
    feeds.trades["KXNCAAMBGAME-26DEC21MASSLAMER-AMER"] = [(EIGHT_PM_TS - 60, 0.30)]
    result = markets.get_upsets(sport="cbb", date=DAY)
    assert (("Home Team", 30) in upsets(result)) is priced


def test_without_espn_s_school_names_a_bracketed_school_is_not_its_namesake(feeds):
    away = ("MOH", "Miami (OH) RedHawks", "70")
    result = _schools(
        feeds, away, ("OHIO", "Ohio Bobcats", "60"), "MIAOHIO", ("MIA", "OHIO"), {"MIA": "Miami", "OHIO": "Ohio"}, "MIA"
    )
    assert result["data"]["games_with_a_price"] == 0


# --- The 24 hours: a start off the hour still gets its whole day. ---


@pytest.mark.parametrize("start", ["2026-12-22T00:30Z", "2026-12-22T00:15Z"])
@pytest.mark.parametrize("before, priced", [(86399, True), (86340, True), (86400, False), (86401, False)])
def test_a_start_off_the_hour_reads_the_first_part_hour_by_the_minute(feeds, start, before, priced):
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"), start)]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(ts(start) - before, 0.4999), (ts(start) + 60, 0.2)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert upsets(result) == ([("Phoenix Suns", 49.99)] if priced else [])
    assert connector._cacheable_odds(result)


def test_a_start_on_the_hour_needs_no_part_hour(feeds):
    night(feeds)
    markets.get_upsets(sport="nba", date=DAY)
    assert len(feeds.kalshi_sent("candlesticks")) == 1


# --- Price history Kalshi sends that cannot be read is not "no trade". ---


def _minute_reply(body):
    def reply(real, query):
        return (json.dumps(body).encode(), None) if query["period_interval"] == "1" else real(query)

    return reply


@pytest.mark.parametrize(
    "body",
    [
        {"markets": [None]},
        {"markets": [{"market_ticker": [], "candlesticks": []}]},
        {"markets": [{"market_ticker": "KXNBAGAME-26DEC21PHXMIN-PHX", "candlesticks": "bad"}]},
        {"markets": [{"market_ticker": "KXNBAGAME-26DEC21PHXMIN-PHX", "candlesticks": [1]}]},
        {
            "markets": [
                {
                    "market_ticker": "KXNBAGAME-26DEC21PHXMIN-PHX",
                    "candlesticks": [{"end_period_ts": EIGHT_PM_TS, "price": {"close_dollars": []}}],
                }
            ]
        },
        {
            "markets": [
                {"market_ticker": "KXNBAGAME-26DEC21PHXMIN-PHX", "candlesticks": [{"end_period_ts": "x", "price": {}}]}
            ]
        },
        {"markets": []},  # the market asked for is missing
        {"markets": "none"},
    ],
)
def test_price_history_that_cannot_be_read_is_said_and_never_priced_from_the_hours(feeds, body):
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"))]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 7200, 0.17), (EIGHT_PM_TS - 60, 0.90)]
    real = feeds._candles
    feeds._candles = lambda q: _minute_reply(body)(real, q)
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False and "price history that cannot be read" in result["message"]
    assert not connector._cacheable_odds(result)


def test_one_market_missing_from_a_reply_fails_the_request_not_only_that_game(feeds):
    night(feeds)
    real = feeds._candles

    def drop(query):
        body, err = real(query)
        reply = json.loads(body)
        reply["markets"] = [m for m in reply["markets"] if "PHX" not in m["market_ticker"]]
        return json.dumps(reply).encode(), err

    feeds._candles = drop
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False and not connector._cacheable_odds(result)


# --- A request the call's budget did not send is a cut, not a failure. ---


def test_a_price_read_the_budget_did_not_send_is_a_cut(feeds, monkeypatch):
    night(feeds)
    monkeypatch.setattr(kalshi, "_SEARCH_PAGE_BUDGET", 1)  # the listing, and nothing after it
    result = markets.get_upsets(sport="nba", date=DAY)
    why = "price history not read past this call's budget of 1 requests"
    assert result["status"] is False and why in result["message"]
    assert result["data"] is None or result["data"]["listing_gaps"]["cut"] == [why]


def test_a_retry_after_a_429_the_budget_did_not_send_is_a_cut(feeds, monkeypatch):
    night(feeds)
    monkeypatch.setattr(kalshi, "_SEARCH_PAGE_BUDGET", 2)  # the listing and the 429; not the retry
    monkeypatch.setattr(kalshi.time, "sleep", lambda seconds: None)
    fake = kalshi._http_fetch

    def too_many(request, timeout=None, context=None):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

    def fetch(url):
        if "candlesticks" not in url:
            return fake(url)
        monkeypatch.setattr(kalshi.urllib.request, "urlopen", too_many)
        return kalshi._live_http_fetch(url)

    monkeypatch.setattr(kalshi, "_http_fetch", fetch)
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "price history not read past this call's budget of 2 requests" in result["message"]
    assert "price history failed" not in result["message"]


def test_a_listing_read_the_budget_did_not_send_is_a_cut(feeds, monkeypatch):
    night(feeds)
    monkeypatch.setattr(kalshi, "_SEARCH_PAGE_BUDGET", 0)
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False
    assert "KXNBAGAME not read past this call's budget of 0 requests" in result["message"]


# --- Requests Kalshi accepts. ---


def test_no_request_asks_for_more_than_a_hundred_markets(feeds):
    feeds.games["nba"], feeds.markets["KXNBAGAME"] = [], []
    for i in range(150):
        away, home = code(i, "A"), code(i, "H")
        feeds.games["nba"].append(game((away, f"Away {i}", "10"), (home, f"Home {i}", "5")))
        feeds.markets["KXNBAGAME"] += listing(f"KXNBAGAME-26DEC21{away}{home}", (away, home), away)
        feeds.trades[f"KXNBAGAME-26DEC21{away}{home}-{away}"] = [(EIGHT_PM_TS - 60, 0.3)]
    result = markets.get_upsets(sport="nba", date=DAY)
    sizes = sorted(len(q["market_tickers"].split(",")) for _, _, q in feeds.kalshi_sent("candlesticks"))
    assert sizes == [50, 100] and result["data"]["games_with_a_price"] == 150


def test_a_market_not_under_its_event_is_not_that_event_s(feeds):
    night(feeds)
    for market in feeds.markets["KXNBAGAME"]:
        if market["event_ticker"] == "KXNBAGAME-26DEC21PHXMIN":
            market["ticker"] = market["ticker"].replace("PHXMIN", "PHXMIX")
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]


# --- Scores. ---


@pytest.mark.parametrize(
    "home_score",
    ["120", {"value": 120}, {"value": 120.0, "displayValue": "120"}],
)
def test_a_flagged_winner_with_the_lower_score_is_no_result(feeds, home_score):
    night(feeds)
    event = feeds.games["nba"][0]
    for side in event["competitions"][0]["competitors"]:
        if side["homeAway"] == "home":
            side["score"] = home_score
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]
    assert {
        "sport": "nba",
        "game": "Phoenix Suns at Minnesota Timberwolves",
        "reason": "ESPN's winner and final score disagree",
    } in result["data"]["without_a_price"]


def test_a_score_too_large_to_read_is_no_score(feeds):
    night(feeds)
    feeds.games["nba"][0]["competitions"][0]["competitors"][1]["score"] = 10**400
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["without_a_price"][0]["reason"] == "ESPN shows no final score"


def test_a_tie_still_makes_a_later_meeting_a_repeat(feeds):
    night(feeds)
    feeds.games["nba"][0] = game(("PHX", "Phoenix Suns", "99"), ("MIN", "Minnesota Timberwolves", "99"), winner=None)
    feeds.games["nba"].append(
        game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"), "2026-12-22T03:00Z")
    )
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]
    assert result["data"]["ties"] == ["Phoenix Suns at Minnesota Timberwolves"]


# --- Arguments and the cache. ---


@pytest.mark.parametrize("sport", [False, 0, 1, ["nba"]])
def test_a_sport_that_is_not_text_is_refused(feeds, sport):
    result = markets.get_upsets(sport=sport, date=DAY)
    assert result["status"] is False and "Invalid sport" in result["message"]


def test_a_whole_number_limit_is_answered_from_the_cache(feeds, monkeypatch, tmp_path):
    night(feeds)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "on")
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    reads, real = [], connector._fetch_all_schedules
    monkeypatch.setattr(connector, "_fetch_all_schedules", lambda *a, **k: reads.append(a) or real(*a, **k))
    first = markets.get_upsets(sport="nba", date=DAY, limit=1)
    assert markets.get_upsets(sport="nba", date=DAY, limit=1) == first and len(reads) == 1
    assert len(markets.get_upsets(sport="nba", date=DAY, limit=2)["data"]["upsets"]) == 2 and len(reads) == 2


@pytest.mark.parametrize(
    "score, read",
    [
        ({"value": 120}, "120"),
        ({"value": 120.0}, "120"),
        ({"value": 10**400}, str(10**400)),
        ({"displayValue": "7", "value": 9}, "7"),
        ({"value": None}, None),
        ({}, None),
    ],
)
def test_a_score_object_is_read_by_its_value_when_it_has_no_display_text(score, read):
    assert _espn_base.normalize_score(score) == read


def test_a_player_s_game_without_both_scores_shows_none():
    from sports_skills import _espn_player

    event = {
        "status": "closed",
        "competitors": [{"team": {"id": "1"}, "score": None}, {"team": {"id": "2", "name": "B"}, "score": "3"}],
    }
    assert "score" not in _espn_player._game(event, "1", ZoneInfo("UTC"))


@pytest.mark.parametrize("trade, priced", [(EIGHT_PM_TS - 7200, 3), (EIGHT_PM_TS - 90000, 0)])
def test_a_start_on_the_hour_reads_minutes_then_hours_only(feeds, trade, priced):
    night(feeds)
    for ticker in list(feeds.trades):
        feeds.trades[ticker] = [(trade, 0.3)]
    result = markets.get_upsets(sport="nba", date=DAY)
    periods = [q["period_interval"] for _, _, q in feeds.kalshi_sent("candlesticks")]
    assert periods == ["1", "60"] and result["data"]["games_with_a_price"] == priced


def test_a_game_whose_minutes_failed_is_not_priced_from_its_hours(feeds, monkeypatch):
    night(feeds)
    monkeypatch.setattr(connector, "_KALSHI_CANDLE_CAP", 100)  # one game per minute request, all in one hourly
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 7200, 0.17)]
    real = feeds._candles
    feeds._candles = lambda q: (
        (None, {"error": True, "message": "HTTP 503"})
        if q["period_interval"] == "1" and "PHX" in q["market_tickers"]
        else real(q)
    )
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]
    assert {
        "sport": "nba",
        "game": "Phoenix Suns at Minnesota Timberwolves",
        "reason": "price history failed: HTTP 503",
    } in result["data"]["without_a_price"]
    assert not connector._cacheable_odds(result)


def test_a_later_meeting_not_yet_played_still_makes_the_listing_ambiguous(feeds):
    night(feeds)
    feeds.games["nba"].append(
        game(
            ("PHX", "Phoenix Suns", None),
            ("MIN", "Minnesota Timberwolves", None),
            "2026-12-22T03:00Z",
            status="SCHEDULED",
            winner=None,
        )
    )
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]


def test_a_market_filed_under_another_game_s_event_is_neither_s(feeds):
    night(feeds)
    for market in feeds.markets["KXNBAGAME"]:
        if market["event_ticker"] == "KXNBAGAME-26DEC21PHXMIN":
            market["event_ticker"] = "KXNBAGAME-26DEC212000PHXMIN"  # an event its tickers are not under
    result = markets.get_upsets(sport="nba", date=DAY)
    assert "Phoenix Suns" not in [winner for winner, _ in upsets(result)]


# --- Round three: what ESPN and Kalshi send is read for what it says, not for what it resembles. ---


def test_a_neutral_flag_that_is_not_the_json_true_is_not_neutral(feeds):
    # Met twice that day, the other order is read for neither meeting unless the site is neutral.
    result = _neutral(feeds, neutral="false", again=True)
    assert result["data"]["upsets"] == []
    assert result["data"]["without_a_price"][0]["reason"].endswith("away then home; not used for it")


def test_half_a_listing_is_named_and_the_whole_one_of_the_neutral_site_game_is_read(feeds):
    duke, ttu = (
        ("DUKE", "Duke Blue Devils", "75", "Duke", "Duke"),
        ("TTU", "Texas Tech Red Raiders", "70", "Texas Tech", "Texas Tech"),
    )
    feeds.games["cbb"] = [game(duke, ttu, neutral=True)]
    feeds.markets["KXNCAAMBGAME"] = listing("KXNCAAMBGAME-26DEC21DUKETTU", ("TTU",), "TTU")  # the loser's only
    feeds.markets["KXNCAAMBGAME"] += listing(
        "KXNCAAMBGAME-26DEC21TTUDUKE", ("TTU", "DUKE"), "DUKE", labels={"TTU": "Texas Tech", "DUKE": "Duke"}
    )
    feeds.trades["KXNCAAMBGAME-26DEC21TTUDUKE-DUKE"] = [(EIGHT_PM_TS - 120, 0.41)]
    result = markets.get_upsets(sport="cbb", date=DAY)
    assert upsets(result) == [("Duke Blue Devils", 41)]
    assert any("KXNCAAMBGAME-26DEC21DUKETTU " in warning for warning in result["data"]["warnings"])


@pytest.mark.parametrize("start", [None, ""])
@pytest.mark.parametrize("neutral", [True, False])
@pytest.mark.parametrize("swapped", [False, True])  # the second meeting in either order
def test_a_second_meeting_of_the_two_teams_without_a_start_still_counts(feeds, start, neutral, swapped):
    duke, ttu = (
        ("DUKE", "Duke Blue Devils", "75", "Duke", "Duke"),
        ("TTU", "Texas Tech Red Raiders", "70", "Texas Tech", "Texas Tech"),
    )
    feeds.games["cbb"] = [
        game(duke, ttu, neutral=neutral),
        game(*((ttu, duke) if swapped else (duke, ttu)), start, status="SCHEDULED", winner=None),
    ]
    pair = "TTUDUKE" if neutral else "DUKETTU"  # the other order needs a reversal, ESPN's order does not
    feeds.markets["KXNCAAMBGAME"] = listing(
        f"KXNCAAMBGAME-26DEC21{pair}", ("TTU", "DUKE"), "DUKE", labels={"TTU": "Texas Tech", "DUKE": "Duke"}
    )
    feeds.trades[f"KXNCAAMBGAME-26DEC21{pair}-DUKE"] = [(EIGHT_PM_TS - 120, 0.41)]
    result = markets.get_upsets(sport="cbb", date=DAY)
    # Only a home game in ESPN's order is still its own: the other meeting would be listed the other way.
    assert result["data"]["games_with_a_price"] == (1 if swapped and not neutral else 0)


@pytest.mark.parametrize("page", [b'{"markets": []}', b'{"markets": [{"market_ticker": 7}]}'])
def test_price_history_kalshi_keeps_sending_unreadable_costs_one_request_per_page(feeds, page):
    # A malformed reply is Kalshi's page like any other: kept for its time, named on every answer.
    night(feeds)
    feeds._candles = lambda q: (page, None)
    for _ in range(10):
        result = markets.get_upsets(sport="nba", date=DAY)
        assert result["status"] is False and "price history failed" in result["message"]
        assert not connector._cacheable_odds(result)
    assert len(feeds.kalshi_sent("candlesticks")) == 1 and len(feeds.kalshi_sent("markets")) == 1


def test_a_listing_page_kalshi_keeps_sending_unreadable_costs_one_request(feeds):
    night(feeds)
    feeds.listing = lambda series, query: (b'{"markets": {"ticker": "x"}}', None)
    for _ in range(10):
        result = markets.get_upsets(sport="nba", date=DAY)
        assert "Kalshi sent a page without a list of markets" in json.dumps(result)
    assert len(feeds.kalshi_sent("markets")) == 1 and feeds.kalshi_sent("candlesticks") == []


def test_a_good_page_another_reader_filled_is_never_removed(feeds, monkeypatch):
    # This read got a malformed page; while it judged it, another reader stored a good one.
    night(feeds)
    real, sent = feeds._candles, []
    feeds._candles = lambda q: sent.append(q) or (b'{"markets": []}', None)
    judge = connector._candle_series

    def refilled(reply, tickers):
        for key in [key for key in kalshi._cache if "candlesticks" in key]:
            body, _ = real(sent[-1])
            kalshi._cache_set(key, json.loads(body), 3600)
        return judge(reply, tickers)

    monkeypatch.setattr(connector, "_candle_series", refilled)
    assert markets.get_upsets(sport="nba", date=DAY)["status"] is False
    monkeypatch.setattr(connector, "_candle_series", judge)
    assert upsets(markets.get_upsets(sport="nba", date=DAY)) == [("Charlotte Hornets", 20), ("Phoenix Suns", 40)]
    assert len(sent) == 1  # the good page was read from the cache, not sent for again


@pytest.mark.parametrize("second, priced", [(0.17, True), (0.91, False), (None, False)])
def test_two_candles_for_one_period_must_agree(feeds, second, priced):
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"))]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 60, 0.17)]
    real = feeds._candles

    def doubled(query):
        body, err = real(query)
        reply = json.loads(body)
        for market in reply["markets"]:
            last = next(c for c in market["candlesticks"] if c["end_period_ts"] == EIGHT_PM_TS - 60)
            price = {"close_dollars": f"{second:.4f}"} if second is not None else {"previous_dollars": "0.5000"}
            market["candlesticks"].append({"end_period_ts": last["end_period_ts"], "price": price})
        return json.dumps(reply).encode(), err

    feeds._candles = doubled
    result = markets.get_upsets(sport="nba", date=DAY)
    if priced:
        assert upsets(result) == [("Phoenix Suns", 17)]
    else:
        assert result["status"] is False and "price history failed" in result["message"]


def _labelled(feeds, label, code="MASS", boston_short="UMass Boston", opponent_short="Opp A"):
    """UMass at Opp A and UMass Boston at Opp B on one day; Kalshi lists the first under ``code``."""
    feeds.games["cbb"] = [
        game(
            ("MASS", "Massachusetts Minutemen", "82", "Massachusetts", "UMass"),
            ("OPA", "Opp A", "75", "Opp A", opponent_short),
        ),
        game(
            ("MBOS", "UMass Boston Beacons", "82", "UMass Boston", boston_short),
            ("OPB", "Opp B", "75", "Opp B", "Opp B"),
        ),
    ]
    ticker = f"KXNCAAMBGAME-26DEC21{code}OPA"
    feeds.markets["KXNCAAMBGAME"] = listing(ticker, (code, "OPA"), code, labels={code: label, "OPA": "Opp A"})
    feeds.trades[f"{ticker}-{code}"] = [(EIGHT_PM_TS - 60, 0.13)]
    return markets.get_upsets(sport="cbb", date=DAY)


@pytest.mark.parametrize("code", ["MASS", "UMA"])  # ESPN's code, and one learned from the label
@pytest.mark.parametrize(
    "kwargs, priced",
    [
        ({"label": "UMass"}, True),
        ({"label": "Massachusetts"}, True),
        ({"label": "UMass Boston"}, False),  # the other school's name on this school's code
        ({"label": "UMass", "boston_short": "UMass"}, True),  # a name two schools share, but only one plays Opp A
        ({"label": "UMass", "opponent_short": "UMass"}, False),  # shared with its own opponent
    ],
)
def test_a_label_naming_another_school_that_day_is_refused_whatever_the_code(feeds, code, kwargs, priced):
    result = _labelled(feeds, code=code, **kwargs)
    assert (upsets(result) == [("Massachusetts Minutemen", 13)]) is priced
    if not priced:
        assert result["data"]["games_with_a_price"] == 0
        assert result["data"]["without_a_price"][0]["reason"].startswith(f"Kalshi listing KXNCAAMBGAME-26DEC21{code}OPA ")


@pytest.mark.parametrize("other_short", ["SC Upstate", "USC"])
def test_an_abbreviation_two_schools_go_by_is_settled_by_the_opponent(feeds, other_short):
    feeds.games["cbb"] = [
        game(("USC", "USC Trojans", "82", "USC", "USC"), ("OPA", "Opp A", "75", "Opp A", "Opp A")),
        game(
            ("UPST", "South Carolina Upstate Spartans", "82", "South Carolina Upstate", other_short),
            ("OPB", "Opp B", "75", "Opp B", "Opp B"),
        ),
    ]
    ticker = "KXNCAAMBGAME-26DEC21KUSCOPA"
    feeds.markets["KXNCAAMBGAME"] = listing(ticker, ("KUSC", "OPA"), "KUSC", labels={"KUSC": "USC", "OPA": "Opp A"})
    feeds.trades[f"{ticker}-KUSC"] = [(EIGHT_PM_TS - 60, 0.13)]
    result = markets.get_upsets(sport="cbb", date=DAY)
    assert upsets(result) == [("USC Trojans", 13)]


def test_an_empty_score_object_is_no_score_not_zero(feeds):
    night(feeds)
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", {}), ("MIN", "Minnesota Timberwolves", "101"), winner="home")]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["upsets"] == [] and result["data"]["games_with_a_price"] == 0
    assert "ESPN shows no final score" in json.dumps(result)


def test_price_time_is_the_minute_of_the_trade_used_in_the_hour_before_the_start(feeds):
    # 00:15Z start, its only trade at 23:15Z: in the minute stage, so its own minute, not the hour's end.
    start = "2026-12-22T00:15Z"
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"), start)]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(ts(start) - 3600, 0.24)]
    (upset,) = markets.get_upsets(sport="nba", date=DAY)["data"]["upsets"]
    assert (upset["winner_chance_before"], upset["price_time"]) == (24, "2026-12-21T23:15Z")
    assert len(feeds.kalshi_sent()) == 2  # the listing and one minute request


@pytest.mark.parametrize(
    "before, priced, at",
    [
        (29, False, None),  # in the minute that ends after the start
        (30, True, "2026-12-22T00:15Z"),
        (86369, True, "2026-12-21T00:17Z"),  # 00:16:01, in the minute to 00:17
        (86370, False, None),  # in the minute that begins before the 24 hours
    ],
)
def test_a_start_off_the_minute_prices_only_whole_minutes_inside_the_day(feeds, before, priced, at):
    start = "2026-12-22T00:15:30Z"
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"), start)]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(ts(start) - before, 0.31)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert [u["price_time"] for u in result["data"]["upsets"]] == ([at] if priced else [])


@pytest.mark.parametrize("league", ["nba", "nhl", "mlb", "wnba", "cbb", "cfb", "nfl"])
@pytest.mark.parametrize("flag, neutral", [(True, True), (False, False), ("false", False), ("true", False), (1, False)])
def test_every_league_reads_only_json_true_as_a_neutral_site(league, flag, neutral):
    import importlib

    module = importlib.import_module(f"sports_skills.{league}._connector")
    competition = {"date": EIGHT_PM, "status": {"type": {"name": "STATUS_FINAL"}}, "competitors": []}
    event = {"id": "1", "competitions": [{**competition, "neutralSite": flag}]}
    assert module._normalize_event(event)["neutral_site"] is neutral


def test_a_price_request_is_sized_by_its_latest_end_not_its_last_row_s(feeds, monkeypatch):
    # Both minute windows open at 00:01Z; the first by ticker ends at 01:59Z, the second at 01:01Z.
    # Together they need 2 x 120 candles; sized by the second row's end they would seem to need 2 x 62.
    monkeypatch.setattr(connector, "_KALSHI_CANDLE_CAP", 200)
    feeds.games["nba"] = [
        game(("AAA", "Team A", "101"), ("AAB", "Team B", "99"), "2026-12-22T01:59Z"),
        game(("BBA", "Team C", "101"), ("BBB", "Team D", "99"), "2026-12-22T01:01Z"),
    ]
    feeds.markets["KXNBAGAME"] = [
        *listing("KXNBAGAME-26DEC21AAAAAB", ("AAA", "AAB"), "AAA"),
        *listing("KXNBAGAME-26DEC21BBABBB", ("BBA", "BBB"), "BBA"),
    ]
    feeds.trades["KXNBAGAME-26DEC21AAAAAB-AAA"] = [(ts("2026-12-22T01:30Z"), 0.30)]
    feeds.trades["KXNBAGAME-26DEC21BBABBB-BBA"] = [(ts("2026-12-22T00:30Z"), 0.35)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert upsets(result) == [("Team A", 30), ("Team C", 35)]
    assert len(feeds.kalshi_sent("candlesticks")) == 2


def test_the_first_minute_of_the_minute_stage_is_read(feeds):
    # A 01:00Z start reads minutes after 00:00Z: a trade at 00:00:30Z is in the minute to 00:01Z.
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"))]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 3600 + 30, 0.33)]
    (upset,) = markets.get_upsets(sport="nba", date=DAY)["data"]["upsets"]
    assert (upset["winner_chance_before"], upset["price_time"]) == (33, "2026-12-22T00:01Z")


def test_price_history_with_a_market_sent_twice_cannot_be_read(feeds):
    night(feeds)
    real = feeds._candles

    def twice(query):
        body, err = real(query)
        reply = json.loads(body)
        reply["markets"].append(reply["markets"][0])
        return json.dumps(reply).encode(), err

    feeds._candles = twice
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["status"] is False and "price history failed" in result["message"]


def test_a_last_trade_at_zero_is_a_price_not_a_missing_one(feeds):
    feeds.games["nba"] = [game(("PHX", "Phoenix Suns", "101"), ("MIN", "Minnesota Timberwolves", "99"))]
    feeds.markets["KXNBAGAME"] = listing("KXNBAGAME-26DEC21PHXMIN", ("PHX", "MIN"), "PHX")
    feeds.trades["KXNBAGAME-26DEC21PHXMIN-PHX"] = [(EIGHT_PM_TS - 60, 0.0)]
    result = markets.get_upsets(sport="nba", date=DAY)
    assert result["data"]["games_with_a_price"] == 1 and result["data"]["without_a_price"] == []
    assert [u["winner_price"] for u in result["data"]["upsets"]] == [0.0]


def test_a_college_game_of_the_next_venue_day_does_not_unprice_this_one(feeds):
    # ESPN's list for a date may carry a game played on the next day; each day is judged on its own.
    feeds.games["cbb"] = [
        game(("ILL", "Illinois Fighting Illini", "80", "Illinois"), ("MIZ", "Missouri Tigers", "84", "Missouri"), winner="home"),
        game(("DUKE", "Duke Blue Devils", "70", "Duke"), ("BAY", "Baylor Bears", "60", "Baylor"), "2026-12-22T17:00Z", status="SCHEDULED", winner=None),
    ]
    ticker = "KXNCAAMBGAME-26DEC21ILLMIZ"  # codes only: priced only on a day checked whole
    feeds.markets["KXNCAAMBGAME"] = [
        dict(row, title="", yes_sub_title="") for row in listing(ticker, ("ILL", "MIZ"), "MIZ")
    ]
    feeds.trades[f"{ticker}-MIZ"] = [(EIGHT_PM_TS - 60, 0.30)]
    assert upsets(markets.get_upsets(sport="cbb", date=DAY)) == [("Missouri Tigers", 30)]


def test_a_home_game_kalshi_lists_the_other_way_round_is_priced_when_the_two_meet_once(feeds):
    # Kalshi's DREXLAS for ESPN's La Salle at Drexel, not neutral: the only meeting of the two that day.
    feeds.games["cbb"] = [
        game(("LAS", "La Salle Explorers", "74", "La Salle"), ("DREX", "Drexel Dragons", "64", "Drexel")),
    ]
    ticker = "KXNCAAMBGAME-26DEC21DREXLAS"
    feeds.markets["KXNCAAMBGAME"] = listing(ticker, ("DREX", "LAS"), "LAS", labels={"DREX": "Drexel", "LAS": "La Salle"})
    feeds.trades[f"{ticker}-LAS"] = [(EIGHT_PM_TS - 60, 0.38)]
    assert upsets(markets.get_upsets(sport="cbb", date=DAY)) == [("La Salle Explorers", 38)]
    # A second meeting that day: which one the listing is, is unknown.
    _espn_base._cache.clear()
    kalshi._cache.clear()
    feeds.games["cbb"].append(
        game(("LAS", "La Salle Explorers", "0", "La Salle"), ("DREX", "Drexel Dragons", "0", "Drexel"), "2026-12-22T03:00Z", status="SCHEDULED", winner=None)
    )
    result = markets.get_upsets(sport="cbb", date=DAY)
    assert result["data"]["upsets"] == []
    assert result["data"]["without_a_price"][0]["reason"].endswith("away then home; not used for it")


@pytest.mark.parametrize(
    "other, priced",
    [
        (None, True),
        # Another team of the day with ESPN's code UTM: the code is no longer that school's alone.
        (("UTM", "Utah Tech Trailblazers", "0", "Utah Tech"), False),
        # Another team of the day whose name the label could be.
        (("TNST", "Tennessee State Tigers", "0", "Tennessee State"), False),
    ],
)
def test_a_label_espn_does_not_spell_is_read_by_the_school_s_own_code(feeds, other, priced):
    # Kalshi's UTMDAV labels ESPN's UT Martin "Tennessee-Martin"; Davidson is named.
    feeds.games["cbb"] = [
        game(("UTM", "UT Martin Skyhawks", "70", "UT Martin"), ("DAV", "Davidson Wildcats", "60", "Davidson")),
    ]
    if other:
        feeds.games["cbb"].append(game(other, ("BAY", "Baylor Bears", "0", "Baylor"), "2026-12-22T03:00Z", status="SCHEDULED", winner=None))
    ticker = "KXNCAAMBGAME-26DEC21UTMDAV"
    labels = {"UTM": "Tennessee-Martin", "DAV": "Davidson"}
    feeds.markets["KXNCAAMBGAME"] = listing(ticker, ("UTM", "DAV"), "UTM", labels=labels)
    feeds.trades[f"{ticker}-UTM"] = [(EIGHT_PM_TS - 60, 0.31)]
    result = markets.get_upsets(sport="cbb", date=DAY)
    assert upsets(result) == ([("UT Martin Skyhawks", 31)] if priced else [])
    if not priced:
        reason = result["data"]["without_a_price"][0]["reason"]
        assert "names 'Tennessee-Martin'" in reason and "which is not a name ESPN gives" in reason


def test_a_week_prices_the_same_college_games_as_its_days(feeds):
    # DREXLAS (the other order, one meeting) on Sunday, UTMDAV (a label read by its code) on Monday.
    sunday = "2026-12-20T20:00Z"
    feeds.by_day = {
        "20261220": [game(("LAS", "La Salle Explorers", "74", "La Salle"), ("DREX", "Drexel Dragons", "64", "Drexel"), start=sunday)],
        "20261221": [game(("UTM", "UT Martin Skyhawks", "70", "UT Martin"), ("DAV", "Davidson Wildcats", "60", "Davidson"))],
    }
    feeds.markets["KXNCAAMBGAME"] = [
        *listing("KXNCAAMBGAME-26DEC20DREXLAS", ("DREX", "LAS"), "LAS", closed="2026-12-20T23:00Z", labels={"DREX": "Drexel", "LAS": "La Salle"}),
        *listing("KXNCAAMBGAME-26DEC21UTMDAV", ("UTM", "DAV"), "UTM", labels={"UTM": "Tennessee-Martin", "DAV": "Davidson"}),
    ]
    feeds.trades["KXNCAAMBGAME-26DEC20DREXLAS-LAS"] = [(ts(sunday) - 60, 0.38)]
    feeds.trades["KXNCAAMBGAME-26DEC21UTMDAV-UTM"] = [(EIGHT_PM_TS - 60, 0.31)]
    week = upsets(markets.get_upsets(sport="cbb", date=DAY, days=2))
    days = [u for day in ("2026-12-20", DAY) for u in upsets(markets.get_upsets(sport="cbb", date=day))]
    assert week == sorted(days, key=lambda u: u[1]) == [("UT Martin Skyhawks", 31), ("La Salle Explorers", 38)]
