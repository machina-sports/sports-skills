"""The value scan prices the game it names, with that game's contract, and says when it cannot.

No network: every provider read goes through `_replay.fetch`, served here from
small payloads in each API's shape, or a 503.
"""

import json
from urllib.parse import unquote, urlparse

import pytest

from sports_skills import _espn_base, _replay, markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.polymarket import _connector as polymarket

DOWN = (None, {"error": True, "status_code": 503, "message": "HTTP 503"})


def _espn_game(home, away, start, odds=("-103", "-115"), status="STATUS_SCHEDULED"):
    teams = [
        {"homeAway": side, "team": {"id": str(n), "displayName": name, "abbreviation": code}}
        for n, (side, (name, code)) in enumerate((("home", home), ("away", away)), 1)
    ]
    moneyline = {side: {"close": {"odds": price}} for side, price in zip(("home", "away"), odds)}
    return {
        "id": "1",
        "competitions": [
            {"date": start, "competitors": teams, "odds": [{"moneyline": moneyline}], "status": {"type": {"name": status}}}
        ],
    }


RED_SOX = (("Boston Red Sox", "BOS"), ("Tampa Bay Rays", "TB"))
PACERS = (("Indiana Pacers", "IND"), ("Detroit Pistons", "DET"))


@pytest.fixture
def venues(monkeypatch):
    """Serve ESPN, Kalshi and Polymarket; ``state`` changes what they answer."""
    for module in (_espn_base, kalshi, polymarket):
        monkeypatch.setattr(module, "_cache", {})
    state = {"games": [], "espn_down": set(), "listing": None, "bids": {}, "books_down": False, "poly": None}
    state["book_reads"] = 0
    state["sends"] = {}  # every read, by host

    def body(value):
        return json.dumps(value).encode(), None

    def fetch(url, live_fetch, recordable=None):
        parsed = urlparse(url)
        path = unquote(parsed.path)
        state["sends"].setdefault(parsed.netloc, []).append(url)
        if "espn" in parsed.netloc:
            if any(f"/{sport}/" in path for sport in state["espn_down"]) or "all" in state["espn_down"]:
                return DOWN
            if "by_sport" in state:
                return body({"events": next((g for s, g in state["by_sport"].items() if f"/{s}/" in path), [])})
            return body({"events": state["games"]})
        if "kalshi" in parsed.netloc:
            if "orderbook" in path:
                state["book_reads"] += 1
                if state["books_down"]:
                    return DOWN
                tickers = [path.split("/")[-2]] if path.endswith("/orderbook") else parsed.query.split("tickers=")[1:]
                tickers = [t for chunk in tickers for t in unquote(chunk).split("&")[0].split(",")]
                books = [{"ticker": t, "orderbook_fp": {"no_dollars": [[state["bids"][t[-3:]], "100"]]}} for t in tickers]
                return body({"orderbooks": books} if path.endswith("orderbooks") else {"orderbook_fp": books[0]["orderbook_fp"]})
            if path.endswith("/events"):
                return body({"events": ([state["listing"]] if state["listing"] else []) + state.get("more", [])})
            if "/series/" in path:
                return body({"series": {"fee_type": "quadratic", "fee_multiplier": 1}})
            return DOWN
        if "gamma" in parsed.netloc:
            if path.endswith("/sports"):
                return body([{"sport": "nba", "series": "42"}])
            return body([state["poly"]] if state["poly"] else [])
        if "clob" in parsed.netloc and state["poly"]:
            books = [{"asset_id": t, "bids": [], "asks": [{"price": p, "size": "100"}]} for t, p in (("123", ".59"), ("456", ".475"))]
            return body(books)
        return body([])

    monkeypatch.setattr(_replay, "fetch", fetch)
    return state


def _listing(tail, codes, sport="MLB"):
    ticker = f"KX{sport}GAME-{tail}"
    return {
        "event_ticker": ticker,
        "title": "Tampa Bay vs Boston",
        "markets": [{"ticker": f"{ticker}-{code}", "title": code, "yes_bid": 45, "status": "active"} for code in codes],
    }


def _scan(**params):
    return markets.scan_ev(**{"fee_per_contract": 0, "min_edge": 0, **params})


def test_a_scan_for_the_white_sox_is_not_the_red_sox(venues):
    """ "Chicago White Sox" matched Boston by its last word, "Sox", and showed Boston's edge."""
    venues.update(
        games=[_espn_game(*RED_SOX, "2026-07-17T17:35Z")],
        listing=_listing("26JUL171335TBBOSG1", ("BOS", "TB")),
        bids={"BOS": ".55", "-TB": ".42"},
    )
    other = _scan(sport="mlb", date="2026-07-17", query="Chicago White Sox")
    assert other["data"]["opportunities"] == [] and other["data"]["closest"] == []
    assert other["message"].startswith("No game of Chicago White Sox")
    for query in ("CHW White Sox", "Chicago's White Sox"):
        assert _scan(sport="mlb", date="2026-07-17", query=query)["message"].startswith(f"No game of {query}")
    boston = _scan(sport="mlb", date="2026-07-17", query="Red Sox")["data"]["opportunities"]
    assert [row["identifier"] for row in boston] == ["KXMLBGAME-26JUL171335TBBOSG1-BOS"]


@pytest.mark.parametrize(
    "start, tail",
    [
        ("2026-07-17T17:35Z", "26JUL171910TBBOSG2"),  # the other game of a doubleheader
        ("2026-07-18T00:05Z", "26JUL181610TBBOS"),  # the next day's game, 20:05 Eastern
        ("2026-07-17T17:35Z", "26JUL171335BOSTB"),  # home and away the wrong way round
    ],
)
@pytest.mark.parametrize("query", ["Red Sox", None])
def test_another_meeting_of_the_two_clubs_does_not_price_this_game(venues, start, tail, query):
    venues.update(games=[_espn_game(*RED_SOX, start)], listing=_listing(tail, ("BOS", "TB")))
    venues["bids"] = {"BOS": ".55", "-TB": ".42"}
    data = _scan(sport="mlb", date="2026-07-17", query=query)["data"]
    assert data["opportunities"] == [] and data["closest"] == []
    assert data["skipped"] and "no confirmed market" in data["skipped"][0]["reason"]
    assert f"KXMLBGAME-{tail}" in data["skipped"][0]["reason"]


def test_the_next_days_rematch_is_not_tonights_late_game(venues):
    """A 22:10 Eastern game got a 5-point edge from the next afternoon's contract."""
    venues.update(
        games=[_espn_game(("Los Angeles Dodgers", "LAD"), ("Chicago Cubs", "CHC"), "2026-07-18T02:10Z", ("-110", "-110"))],
        listing=_listing("26JUL181610CHCLAD", ("CHC", "LAD")),
        bids={"CHC": ".42", "LAD": ".55"},
    )
    assert _scan(sport="mlb", date="2026-07-17")["data"]["opportunities"] == []


def test_the_games_own_contract_is_still_priced(venues):
    venues.update(games=[_espn_game(*RED_SOX, "2026-07-17T17:35Z")], listing=_listing("26JUL171335TBBOSG1", ("BOS", "TB")))
    venues["bids"] = {"BOS": ".55", "-TB": ".42"}
    data = _scan(sport="mlb", date="2026-07-17")["data"]
    assert [(row["team"], row["identifier"], row["cost"]) for row in data["opportunities"]] == [
        ("Boston Red Sox", "KXMLBGAME-26JUL171335TBBOSG1-BOS", 0.45)
    ]


@pytest.mark.parametrize(
    "odds, listed",
    [
        (("+900", "-900"), True),  # exactly 10%: at the limit, listed
        (("+899", "-900"), True),  # just above it
        (("+901", "-900"), False),  # just below it
        (("+857", "-1579"), False),  # 0.0999998, shown rounded as 0.1, still below
    ],
)
def test_a_longshot_is_left_out_below_ten_percent_and_only_below(venues, odds, listed):
    venues.update(
        games=[_espn_game(*PACERS, "2026-12-13T21:00Z", odds)],
        listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".94", "DET": ".42"},
    )
    data = _scan(sport="nba", date="2026-12-13")["data"]
    pacers = [row for row in data["opportunities"] if row["team"] == "Indiana Pacers"]
    assert (bool(pacers), data["longshots_left_out"]) == (listed, 0 if listed else 1)


def test_a_schedule_that_could_not_be_read_is_not_a_day_without_the_game(venues):
    venues["espn_down"] = {"all"}
    team = _scan(sport="nba", date="2026-12-13", query="Pacers")
    assert team["status"] is False and "schedule could not be read" in team["message"]
    assert "No game of" not in team["message"]
    every = _scan(sport="all", date="2026-12-13")
    assert every["status"] is False


def test_a_scan_of_every_sport_names_the_sports_it_could_not_read(venues):
    venues.update(
        games=[_espn_game(*PACERS, "2026-12-13T21:00Z")],
        listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".55", "DET": ".42"},
        espn_down={"baseball", "hockey", "football"},
    )
    result = _scan(sport="all", date="2026-12-13")
    assert result["status"] is True and result["data"]["opportunities"]
    assert "Not scanned" in result["message"] and "mlb" in result["message"] and "nhl" in result["message"]
    assert "nba" not in result["message"].split("Not scanned")[1]


def test_a_game_already_over_is_said_to_be_over(venues):
    venues["games"] = [_espn_game(*PACERS, "2026-12-13T21:00Z", status="STATUS_FINAL")]
    result = _scan(sport="nba", date="2026-12-13", query="Pacers")
    assert result["status"] is True and "already over" in result["message"]
    assert "No game of" not in result["message"]


def test_the_closest_price_is_ranked_before_rounding(venues):
    """Kalshi at 0.48750 was listed over Polymarket at 0.48747: both show -0.001 per dollar."""
    market = {
        "id": "77",
        "question": "Pistons vs Pacers",
        "slug": "nba-det-ind-2026-12-13",
        "sportsMarketType": "moneyline",
        "active": True,
        "closed": False,
        "outcomes": ["Pistons", "Pacers"],
        "clobTokenIds": ["123", "456"],
        "outcomePrices": ["0.52", "0.48"],
    }
    venues.update(
        games=[_espn_game(*PACERS, "2026-12-13T21:00Z")],
        listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".53", "DET": ".42"},
        poly={"id": "7", "slug": "nba-det-ind-2026-12-13", "title": "Detroit Pistons vs Indiana Pacers", "markets": [market]},
    )
    closest = markets.scan_ev(sport="nba", date="2026-12-13", query="Pacers", min_edge=0)["data"]["closest"]
    pacers = [(row["venue"], row["cost"]) for row in closest if row["team"] == "Indiana Pacers"]
    assert pacers == [("polymarket", 0.48747)]


def test_a_scan_built_on_a_failed_book_read_is_not_kept(venues, monkeypatch):
    """A 503 on the order books was cached for a minute as "no price"."""
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    venues.update(
        games=[_espn_game(*PACERS, "2026-12-13T21:00Z")],
        listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".55", "DET": ".42"},
        books_down=True,
    )
    down = markets.scan_ev(sport="nba", date="2026-12-13", query="Pacers")["data"]
    assert down["count"] == 0 and any("order book fetch failed" in w for w in down.get("warnings") or [])
    venues["books_down"] = False
    for module in (kalshi, polymarket):
        monkeypatch.setattr(module, "_cache", {})
    back = markets.scan_ev(sport="nba", date="2026-12-13", query="Pacers")["data"]
    assert back["count"] == 1 and not back.get("warnings")


def test_each_batch_of_books_carries_the_time_it_was_read(monkeypatch):
    """Books read in two batches 16 s apart were both stamped when the last arrived: age 0, limit 15."""
    import time
    from datetime import datetime
    from urllib.parse import parse_qs, urlsplit

    from sports_skills.markets import _connector as connector

    monkeypatch.setattr(kalshi, "_cache", {})
    answered = []

    def fetch(url, live_fetch, recordable=None):
        if answered:
            time.sleep(2.1)
        answered.append(url)
        tickers = parse_qs(urlsplit(url).query)["tickers"]
        return json.dumps({"orderbooks": [{"ticker": t, "orderbook_fp": {"no_dollars": [["0.60", "1"]]}} for t in tickers]}).encode(), None

    monkeypatch.setattr(_replay, "fetch", fetch)
    games = [
        {
            "event_id": n,
            "notes": [],
            "identity": {side: {"name": side} for side in ("home", "away")},
            "contracts": {"kalshi": {"home": f"H{n}", "away": f"A{n}"}},
        }
        for n in range(51)  # 102 contracts: two batches of at most 100
    ]
    quotes = connector._slate_asks(games)
    assert len(answered) == 2
    first, last = (datetime.fromisoformat(quotes[n][0]["fetched_at"]) for n in (0, 50))
    assert (last - first).total_seconds() >= 2
    aged = connector._with_quote_ages({"data": {"opportunities": [quotes[0][0]]}})
    assert aged["data"]["opportunities"][0]["quote_age_seconds"] >= 2


LAKERS = (("Los Angeles Lakers", "LAL"), ("Philadelphia 76ers", "PHI"))
RAMS = (("Los Angeles Rams", "LAR"), ("Seattle Seahawks", "SEA"))


def test_a_scan_of_every_sport_for_one_team_reads_only_that_teams_game(venues):
    """'Los Angeles Rams' over every sport also priced the Lakers, and read their books."""
    lakers = _listing("26DEC25PHILAL", ("LAL", "PHI"), "NBA")
    rams = _listing("26DEC25SEALAR", ("LAR", "SEA"), "NFL")
    venues.update(
        by_sport={"nba": [_espn_game(*LAKERS, "2026-12-25T22:00Z")], "nfl": [_espn_game(*RAMS, "2026-12-26T01:15Z")]},
        more=[lakers, rams],
        bids={"LAL": ".55", "PHI": ".42", "LAR": ".55", "SEA": ".42"},
    )
    every = _scan(sport="all", date="2026-12-25", query="Los Angeles Rams")["data"]
    assert [row["identifier"] for row in every["opportunities"]] == ["KXNFLGAME-26DEC25SEALAR-LAR"]
    assert {row["sport"] for row in every["closest"]} == {"nfl"}
    # Each league's open listings are read once, as on a scan without a query; the books
    # and Polymarket are read for the Rams' game only.
    reads = sorted(unquote(url).split("/v2/")[-1] for url in venues["sends"]["api.elections.kalshi.com"])
    assert reads == [
        "events?status=open&with_nested_markets=true&series_ticker=KXNBAGAME&limit=200",
        "events?status=open&with_nested_markets=true&series_ticker=KXNFLGAME&limit=200",
        "markets/orderbooks?tickers=KXNFLGAME-26DEC25SEALAR-LAR&tickers=KXNFLGAME-26DEC25SEALAR-SEA",
    ]
    assert venues["sends"]["gamma-api.polymarket.com"] == ["https://gamma-api.polymarket.com/sports"]


@pytest.mark.parametrize("query", ["Los Angeles Rams", "New York Giants"])
def test_another_leagues_team_is_no_game_of_this_league(venues, query):
    venues.update(
        games=[
            _espn_game(*LAKERS, "2026-12-25T22:00Z"),
            dict(_espn_game((("New York Knicks", "NY")), ("San Antonio Spurs", "SA"), "2026-12-25T17:00Z"), id="2"),
        ],
        more=[_listing("26DEC25PHILAL", ("LAL", "PHI"), "NBA")],
        bids={"LAL": ".55", "PHI": ".42"},
    )
    result = _scan(sport="nba", date="2026-12-25", query=query)
    assert result["data"]["opportunities"] == [] and result["data"]["closest"] == []
    assert result["message"].startswith(f"No game of {query}")


def test_okc_thunder_is_the_oklahoma_city_thunder(venues):
    venues.update(
        games=[_espn_game(("Oklahoma City Thunder", "OKC"), ("Detroit Pistons", "DET"), "2026-12-13T21:00Z")],
        listing=_listing("26DEC13DETOKC", ("OKC", "DET"), "NBA"),
        bids={"OKC": ".55", "DET": ".42"},
    )
    rows = _scan(sport="nba", date="2026-12-13", query="OKC Thunder")["data"]["opportunities"]
    assert [row["identifier"] for row in rows] == ["KXNBAGAME-26DEC13DETOKC-OKC"]


@pytest.mark.parametrize(
    "sport, date, query, pair, ticker",
    [
        ("nba", "2026-12-22", "Pistons vs Thunder", (("Detroit Pistons", "DET"), ("Oklahoma City Thunder", "OKC")), "26DEC22DETOKC"),
        ("nba", "2026-12-25", "76ers Lakers", (("Philadelphia 76ers", "PHI"), ("Los Angeles Lakers", "LAL")), "26DEC25PHILAL"),
        ("nfl", "2026-12-25", "Rams vs Seahawks", (("Los Angeles Rams", "LAR"), ("Seattle Seahawks", "SEA")), "26DEC25LARSEA"),
    ],
)
def test_both_teams_of_the_game_are_its_game(venues, sport, date, query, pair, ticker):
    (_away, away), (_home, home) = pair
    venues.update(
        games=[_espn_game(pair[1], pair[0], f"{date}T23:00Z")],
        listing=_listing(ticker, (away, home), sport.upper()),
        bids={away: ".55", home: ".42"},
    )
    rows = _scan(sport=sport, date=date, query=query)["data"]["opportunities"]
    assert sorted(row["identifier"] for row in rows) == [f"KX{sport.upper()}GAME-{ticker}-{away}"]


@pytest.mark.parametrize("query", ["Thunder vs Lakers", "Lakers vs Thunder"])
def test_two_clubs_that_do_not_meet_are_no_game(venues, query):
    """'Thunder vs Lakers' priced the Lakers' game against Philadelphia, by its last word."""
    venues.update(
        games=[
            _espn_game(*LAKERS, "2026-12-25T22:00Z"),
            dict(_espn_game(("Minnesota Timberwolves", "MIN"), ("Oklahoma City Thunder", "OKC"), "2026-12-26T01:00Z"), id="2"),
        ],
        more=[_listing("26DEC25PHILAL", ("LAL", "PHI"), "NBA"), _listing("26DEC25OKCMIN", ("MIN", "OKC"), "NBA")],
        bids={"LAL": ".55", "PHI": ".42", "MIN": ".55", "OKC": ".42"},
    )
    result = _scan(sport="nba", date="2026-12-25", query=query)
    assert result["data"]["opportunities"] == [] and result["data"]["closest"] == []
    assert result["message"].startswith(f"No game of {query}")


def test_la_lakers_is_the_los_angeles_lakers(venues):
    venues.update(
        games=[_espn_game(*LAKERS, "2026-12-25T22:00Z")],
        listing=_listing("26DEC25PHILAL", ("LAL", "PHI"), "NBA"),
        bids={"LAL": ".55", "PHI": ".42"},
    )
    rows = _scan(sport="nba", date="2026-12-25", query="LA Lakers")["data"]["opportunities"]
    assert [row["identifier"] for row in rows] == ["KXNBAGAME-26DEC25PHILAL-LAL"]


def test_an_earlier_meeting_already_over_makes_a_listing_without_a_start_unsure(venues):
    """Two meetings on one day: a listing that names no start time is not this game's."""
    venues.update(
        games=[
            dict(_espn_game(*PACERS, "2026-12-13T17:00Z", status="STATUS_FINAL"), id="2"),
            _espn_game(*PACERS, "2026-12-13T23:00Z"),
        ],
        listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".55", "DET": ".42"},
    )
    data = _scan(sport="nba", date="2026-12-13")["data"]
    assert data["opportunities"] == [] and "no confirmed market" in data["skipped"][0]["reason"]


def test_a_finished_row_at_the_same_start_makes_the_start_unsure(venues):
    """ESPN listing one meeting twice at one start (one row already final): no row is priced from it."""
    venues.update(
        games=[
            dict(_espn_game(*PACERS, "2026-12-13T21:00Z", status="STATUS_FINAL"), id="2"),
            _espn_game(*PACERS, "2026-12-13T21:00Z"),
        ],
        listing=_listing("26DEC131600DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".55", "DET": ".42"},
    )
    data = _scan(sport="nba", date="2026-12-13")["data"]
    assert data["opportunities"] == [] and "no confirmed market" in data["skipped"][0]["reason"]


def test_an_mlb_listing_without_a_start_is_not_used(venues):
    """An MLB day can hold a doubleheader whose other game ESPN has not listed yet."""
    venues.update(
        games=[_espn_game(*RED_SOX, "2026-07-17T17:35Z")],
        listing=_listing("26JUL17TBBOS", ("BOS", "TB")),
        bids={"BOS": ".55", "-TB": ".42"},
    )
    data = _scan(sport="mlb", date="2026-07-17")["data"]
    assert data["opportunities"] == [] and "no confirmed market" in data["skipped"][0]["reason"]


def test_a_game_espn_lists_twice_is_priced_once(venues):
    game = _espn_game(*PACERS, "2026-12-13T21:00Z")
    venues.update(
        games=[game, game], listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"), bids={"IND": ".55", "DET": ".42"}
    )
    data = _scan(sport="nba", date="2026-12-13")["data"]
    assert [row["identifier"] for row in data["opportunities"]] == ["KXNBAGAME-26DEC13DETIND-IND"]


def test_sides_level_after_rounding_are_ranked_by_their_true_edge(venues):
    """Edges of 0.0371 and 0.0374 both show as 0.037; the larger is first."""
    venues.update(
        games=[
            _espn_game(*PACERS, "2026-12-13T21:00Z", ("+100", "+100")),
            dict(
                _espn_game(("Boston Celtics", "BOS"), ("Miami Heat", "MIA"), "2026-12-13T23:00Z", ("+100", "+100")),
                id="2",
            ),
        ],
        more=[
            _listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
            _listing("26DEC13MIABOS", ("BOS", "MIA"), "NBA"),
        ],
        bids={"IND": ".5371", "DET": ".40", "BOS": ".5374", "MIA": ".40"},
    )
    rows = _scan(sport="nba", date="2026-12-13")["data"]["opportunities"]
    assert [(row["team"], row["edge"]) for row in rows] == [("Boston Celtics", 0.037), ("Indiana Pacers", 0.037)]


def test_an_arbitrage_scan_built_on_a_failed_book_read_says_so(venues):
    venues.update(
        games=[_espn_game(*PACERS, "2026-12-13T21:00Z")],
        listing=_listing("26DEC13DETIND", ("IND", "DET"), "NBA"),
        bids={"IND": ".55", "DET": ".42"},
        books_down=True,
    )
    data = markets.scan_arbitrage(sport="nba", date="2026-12-13", fee_per_contract=0)["data"]
    assert any("order book fetch failed" in w for w in data.get("warnings") or [])


def test_a_priced_game_is_not_said_to_have_no_confirmed_market(venues):
    """Tomorrow's back-to-back listing is refused; tonight's own listing still prices, with no such note."""
    venues.update(
        games=[_espn_game(*PACERS, "2026-12-14T00:30Z")],  # 19:30 Eastern on the 13th
        more=[_listing("26DEC13DETIND", ("IND", "DET"), "NBA"), _listing("26DEC14DETIND", ("IND", "DET"), "NBA")],
        bids={"IND": ".55", "DET": ".42"},
    )
    data = _scan(sport="nba", date="2026-12-13")["data"]
    assert [row["identifier"] for row in data["opportunities"]] == ["KXNBAGAME-26DEC13DETIND-IND"]
    assert not any("no confirmed market" in row["reason"] for row in data["skipped"])


CELTICS = (("Boston Celtics", "BOS"), ("Miami Heat", "MIA"))


@pytest.mark.parametrize("query", ["Boston vs Lakers", "Lakers @ Boston", "Philadelphia vs Celtics"])
def test_a_city_and_a_nickname_that_do_not_meet_are_no_game(venues, query):
    """'Boston vs Lakers' priced the Lakers' game against Philadelphia: Boston was never checked."""
    venues.update(
        games=[_espn_game(*CELTICS, "2026-12-25T19:30Z"), dict(_espn_game(*LAKERS, "2026-12-25T22:00Z"), id="2")],
        more=[_listing("26DEC25MIABOS", ("BOS", "MIA"), "NBA"), _listing("26DEC25PHILAL", ("LAL", "PHI"), "NBA")],
        bids={"BOS": ".55", "MIA": ".42", "LAL": ".55", "PHI": ".42"},
    )
    result = _scan(sport="nba", date="2026-12-25", query=query)
    assert result["data"]["opportunities"] == [] and result["data"]["closest"] == []
    assert result["message"].startswith(f"No game of {query}")


@pytest.mark.parametrize("query", ["Philadelphia vs Lakers", "Philly vs Lakers", "LA vs 76ers", "Lakers @ Philadelphia"])
def test_a_side_that_names_no_other_team_still_prices_the_game(venues, query):
    venues.update(
        games=[_espn_game(*CELTICS, "2026-12-25T19:30Z"), dict(_espn_game(*LAKERS, "2026-12-25T22:00Z"), id="2")],
        more=[_listing("26DEC25MIABOS", ("BOS", "MIA"), "NBA"), _listing("26DEC25PHILAL", ("LAL", "PHI"), "NBA")],
        bids={"BOS": ".55", "MIA": ".42", "LAL": ".55", "PHI": ".42"},
    )
    rows = _scan(sport="nba", date="2026-12-25", query=query)["data"]["opportunities"]
    assert [row["identifier"] for row in rows] == ["KXNBAGAME-26DEC25PHILAL-LAL"]


def _school(game, names):
    """ESPN's location and short name of each school, home first."""
    for row, (location, short) in zip(game["competitions"][0]["competitors"], names):
        row["team"].update(location=location, shortDisplayName=short)
    return game


# A short name naming the school a second time rules nothing out, as before.
@pytest.mark.parametrize("query", ["UMass vs Akron", "UMass @ Akron", "MASS vs Akron", "Massachusetts vs Akron", "UMass vs Massachusetts Minutemen"])
def test_espns_short_name_of_a_school_names_it_beside_a_school_it_is_a_word_of(venues, query):
    """'UMass' is Massachusetts by ESPN's short name, though it is also a word of UMass Lowell."""
    massachusetts = (("Massachusetts Minutemen", "MASS"), ("Akron Zips", "AKR"))
    lowell = (("UMass Lowell River Hawks", "UML"), ("Emerson Lions", "EMER"))
    venues.update(
        games=[
            _school(_espn_game(*massachusetts, "2026-12-30T00:00Z"), (("Massachusetts", "UMass"), ("Akron", "Akron"))),
            dict(_school(_espn_game(*lowell, "2026-12-30T00:00Z"), (("UMass Lowell", "UMass Lowell"), ("Emerson", "Emerson"))), id="2"),
        ],
        listing=dict(_listing("26DEC29AKRMASS", ("MASS", "AKR"), "NCAAMB"), title="Akron vs Massachusetts"),
        bids={"ASS": ".55", "AKR": ".42"},
    )
    rows = _scan(sport="cbb", date="2026-12-29", query=query)["data"]["opportunities"]
    assert [row["identifier"] for row in rows] == ["KXNCAAMBGAME-26DEC29AKRMASS-MASS"]


def test_a_word_of_a_short_name_alone_names_no_school(venues):
    """'Wash' is only part of ESPN's 'Wash St', so it rules nothing out, as before."""
    washington_state = (("Washington State Cougars", "WSU"), ("Oregon State Beavers", "ORST"))
    akron = (("Akron Zips", "AKR"), ("Kent State Golden Flashes", "KENT"))
    venues.update(
        games=[
            _school(_espn_game(*washington_state, "2026-12-30T03:00Z"), (("Washington State", "Wash St"), ("Oregon State", "Oregon St"))),
            dict(_school(_espn_game(*akron, "2026-12-30T00:00Z"), (("Akron", "Akron"), ("Kent State", "Kent St"))), id="2"),
        ],
        listing=dict(_listing("26DEC29KENTAKR", ("AKR", "KENT"), "NCAAMB"), title="Kent State vs Akron"),
        bids={"AKR": ".55", "ENT": ".42"},
    )
    rows = _scan(sport="cbb", date="2026-12-29", query="Wash vs Akron")["data"]["opportunities"]
    assert [row["identifier"] for row in rows] == ["KXNCAAMBGAME-26DEC29KENTAKR-AKR"]


NIGHT = "2026-12-22"
SHARKS = (("Seattle Kraken", "SEA"), ("San Jose Sharks", "SJ"))
DUCKS = (("Anaheim Ducks", "ANA"), ("Vegas Golden Knights", "VGK"))
STARS = (("Dallas Stars", "DAL"), ("Calgary Flames", "CGY"))


def _night(*games):
    """Games of one evening: (teams, ESPN status)."""
    return [{**_espn_game(*teams, f"{NIGHT}T{20 + n}:00Z", status=status), "id": str(n)} for n, (teams, status) in enumerate(games)]


def test_a_scan_when_every_game_has_started_says_so(venues):
    """Dec 22, 2026, 8:43 PM Pacific: "no hockey game had prices", with two of them being played."""
    venues["games"] = _night((SHARKS, "STATUS_IN_PROGRESS"), (DUCKS, "STATUS_END_PERIOD"), (STARS, "STATUS_FINAL"))
    result = _scan(sport="nhl", date=NIGHT)
    assert (result["data"]["games_priced"], result["data"]["games_started"], result["data"]["games_over"]) == (0, 2, 1)
    assert result["message"] == (
        "No game on this date is left to scan: 2 have started and 1 is over, and this scan prices a game only before"
        " it starts. The games that have started can still have prices: see get_game_lines. Scan the next date for value."
    )


def test_a_scan_with_a_game_left_counts_those_that_have_started(venues):
    venues["games"] = _night((SHARKS, "STATUS_IN_PROGRESS"), (DUCKS, "STATUS_SCHEDULED"), (STARS, "STATUS_FINAL"))
    result = _scan(sport="nhl", date=NIGHT)
    assert "across 1 pregame game(s)." in result["message"]
    assert result["message"].endswith(" Not scanned: 1 has started and 1 is over.")


def test_a_date_without_games_says_so(venues):
    assert _scan(sport="nhl", date=NIGHT)["message"] == "No game on this date."


def test_a_postponed_game_is_not_called_started(venues):
    venues["games"] = _night((SHARKS, "STATUS_POSTPONED"))
    result = _scan(sport="nhl", date=NIGHT)
    assert (result["data"]["games_started"], result["data"]["games_over"]) == (0, 0)
    assert "across 0 pregame game(s)." in result["message"]


def test_a_team_whose_game_has_started_is_told_so(venues):
    venues["games"] = _night((SHARKS, "STATUS_IN_PROGRESS"), (DUCKS, "STATUS_SCHEDULED"))
    result = _scan(sport="nhl", date=NIGHT, query="Kraken")
    assert result["message"] == (
        "The game of Kraken on this date has started; this scan prices a game only before it starts."
        " It can still have prices: see get_game_lines."
    )
    assert _scan(sport="nhl", date=NIGHT, query="Ducks")["message"].startswith("0 side(s)")


def test_a_scan_of_every_sport_adds_up_what_has_started(venues):
    venues["by_sport"] = {
        "nhl": _night((SHARKS, "STATUS_IN_PROGRESS"), (STARS, "STATUS_FINAL")),
        "nba": _night((PACERS, "STATUS_HALFTIME")),
    }
    result = _scan(sport="all", date=NIGHT)
    assert (result["data"]["games_started"], result["data"]["games_over"]) == (2, 1)
    assert result["message"].startswith("No game on this date is left to scan: 2 have started and 1 is over,")
