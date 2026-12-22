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

    def body(value):
        return json.dumps(value).encode(), None

    def fetch(url, live_fetch, recordable=None):
        parsed = urlparse(url)
        path = unquote(parsed.path)
        if "espn" in parsed.netloc:
            if any(f"/{sport}/" in path for sport in state["espn_down"]) or "all" in state["espn_down"]:
                return DOWN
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
                return body({"events": [state["listing"]] if state["listing"] else []})
            if "/series/" in path:
                return body({"series": {"fee_type": "quadratic", "fee_multiplier": 1}})
            return DOWN
        if "gamma" in parsed.netloc:
            if path.endswith("/sports"):
                return body([{"sport": "nba", "series": "42"}])
            return body([state["poly"]] if state["poly"] else [])
        if "clob" in parsed.netloc and state["poly"]:
            return body([{"asset_id": t, "asks": [{"price": p, "size": "100"}]} for t, p in (("123", ".59"), ("456", ".475"))])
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
        poly={"title": "Detroit Pistons vs Indiana Pacers", "markets": [market]},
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
