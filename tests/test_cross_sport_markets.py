"""Raw venue fixtures through the public SDK, with no network or live clock."""

from types import SimpleNamespace

import pytest

from sports_skills import markets, polymarket
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

# ESPN abbreviation, venue code and team name, away first. Synthetic dates.
PAIRS = {
    "nba": (("GS", "GSW", "Golden State Warriors"), ("NY", "NYK", "New York Knicks")),
    "nfl": (("JAX", "JAC", "Jacksonville Jaguars"), ("NYG", "NYG", "New York Giants")),
    "nhl": (("BOS", "BOS", "Boston Bruins"), ("TOR", "TOR", "Toronto Maple Leafs")),
    "mlb": (("TB", "TB", "Tampa Bay Rays"), ("BOS", "BOS", "Boston Red Sox")),
    "wnba": (("SEA", "SEA", "Seattle Storm"), ("IND", "IND", "Indiana Fever")),
    "cfb": (("MICH", "MICH", "Michigan Wolverines"), ("OSU", "OSU", "Ohio State Buckeyes")),
    "cbb": (("UNC", "UNC", "North Carolina Tar Heels"), ("DUKE", "DUKE", "Duke Blue Devils")),
}


def book(price):
    """A game market's two bids at a YES price in dollars: YES bid at the price, NO bid at the rest of a dollar.

    A price that is not a finite number in [0, 1] is put on both bids as it is.
    """
    try:
        rest = 1 - float(price)
    except (TypeError, ValueError):
        rest = None
    if type(price) is not str or rest is None or not 0 <= rest <= 1:
        return {"yes_bid_dollars": price, "no_bid_dollars": price}
    return {"yes_bid_dollars": price, "no_bid_dollars": f"{rest:.4f}"}


@pytest.fixture
def slate(monkeypatch):
    assert PAIRS.keys() == connector.SCOREBOARD_SPORTS
    monkeypatch.setenv(connector.ODDS_CACHE_ENV, "0")
    for venue in ("polymarket", "prophetx", "novig", "gemini"):
        monkeypatch.setattr(connector, f"_search_{venue}", lambda *args, **kwargs: [])

    scores, events = {}, {}
    for index, (sport, pair) in enumerate(PAIRS.items()):
        game = {
            "id": str(401000001 + index),
            "name": f"{pair[0][2]} at {pair[1][2]}",
            "start_time": "2026-11-25T22:00Z",
            "status": "scheduled",
            "competitors": [
                {"home_away": side, "team": {"name": name, "abbreviation": abbr}}
                for side, (abbr, _, name) in zip(("away", "home"), pair)
            ],
        }
        scores[sport] = {"events": [game]}
        ticker = f"{connector.KALSHI_SERIES[sport]}GAME-26NOV251700{pair[0][1]}{pair[1][1]}"
        events[sport] = {
            "event_ticker": ticker,
            "title": game["name"],
            "markets": [
                # Kalshi bids both sides of a game market: what YES costs is 100 less the NO bid.
                {"ticker": f"{ticker}-{code}", "title": name, "status": "active", **book(bid)}
                for (_, code, name), bid in zip(pair, ("0.0100", "0.9900"))
            ],
        }

    def module(sport):
        return SimpleNamespace(get_scoreboard=lambda **kwargs: {"status": True, "data": scores[sport]})

    monkeypatch.setattr(connector, "_load_sport_module", module)
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda *args, **kwargs: (list(events.values()), None))
    # A college game's listings are read page by page, the whole series at once.
    monkeypatch.setattr(kalshi, "_request", lambda endpoint, params=None, ttl=0: {"events": list(events.values())})
    return scores, events


def dashboard(view, sport="nba"):
    result = markets.get_todays_markets(sport=sport, view=view, date="2026-11-25")
    assert result["status"], result
    return result["data"]


@pytest.mark.parametrize("view", ["full", "board"])
@pytest.mark.parametrize("sport", PAIRS)
def test_both_views_require_two_independently_active_bids(slate, sport, view):
    _, events = slate
    rows = events[sport]["markets"]
    rows[1]["status"] = "open"
    data = dashboard(view, sport)
    game = data["games"][0]
    quote, = data["moneyline_board"]
    assert (quote["away_probability"], quote["home_probability"]) == (0.01, 0.99)
    assert [m["status"] for m in game["kalshi_markets"][0]["markets"]] == ["active", "open"]
    rows[1]["status"] = "settled"
    data = dashboard(view, sport)
    assert data["moneyline_board"] == []
    game = data["games"][0]
    assert "kalshi_moneyline" not in game
    if view == "board":
        assert not game.get("kalshi_markets")
    else:
        assert game["kalshi_markets"][0]["markets"][1]["status"] == "settled"


def test_all_is_every_sport_as_in_the_value_scan(slate):
    """A parlay asked for sport "all", was refused, and read six boards instead."""
    assert dashboard("board", "all") == dashboard("board", None)


@pytest.mark.parametrize("state", ["inactive", "suspended", "unknown", None, "absent"])
@pytest.mark.parametrize("index", [0, 1])
def test_unknown_or_inactive_status_cannot_inherit_sibling(slate, state, index):
    row = slate[1]["nba"]["markets"][index]
    if state == "absent":
        del row["status"]
    else:
        row["status"] = state
    assert dashboard("board")["moneyline_board"] == []


@pytest.mark.parametrize("view", ["full", "board"])
@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize("duplicate", ["0.0000", "1.0000", "0.0100", "0.0200", "settled"])
def test_duplicates_cannot_invent_confidence(slate, duplicate, before, view):
    rows = slate[1]["nba"]["markets"]
    extra = dict(rows[0])
    if duplicate == "settled":
        extra["status"] = "settled"
    else:
        extra.update(book(duplicate))
    rows.insert(0 if before else 1, extra)
    data = dashboard(view)
    if duplicate in ("0.0000", "1.0000"):
        assert data["moneyline_board"][0]["away_probability"] == 0.01
        assert [m["yes_price"] for m in data["games"][0]["kalshi_markets"][0]["markets"]] == [1, 99]
    else:
        assert data["moneyline_board"] == []


@pytest.mark.parametrize("bid", ["0", "1", "0.006", "0.995", "-0.01", "1.1", "NaN", "inf", True, None])
def test_nonrepresentable_bid_cannot_round_to_live_quote(slate, bid):
    slate[1]["nba"]["markets"][0].update(book(bid))
    assert dashboard("board")["moneyline_board"] == []


@pytest.mark.parametrize("state", ["final", "postponed", "canceled", "unknown", "suspended", "delayed"])
def test_ineligible_fixtures_are_not_ranked(slate, state):
    slate[0]["nba"]["events"][0]["status"] = state
    assert dashboard("board")["moneyline_board"] == []


@pytest.mark.parametrize("flag", [{"partial": True}, {"complete": False}, {"truncated": True}, {"count": 2}])
def test_only_incomplete_sport_withheld_from_combined_ranking(slate, flag):
    slate[0]["nhl"].update(flag)
    data = dashboard("board", sport=None)
    assert data["incomplete_sports"] == ["nhl"]
    assert data["warnings"]
    assert {row["sport"] for row in data["moneyline_board"]} == PAIRS.keys() - {"nhl"}


@pytest.mark.parametrize("sport", sorted(connector.KALSHI_SERIES))
def test_other_leagues_also_keep_per_contract_status(monkeypatch, sport):
    rows = [{"event_ticker": "GAME", "ticker": f"GAME-{status}", "status": status} for status in ("active", "closed")]
    from sports_skills import kalshi as public_kalshi

    monkeypatch.setattr(public_kalshi, "search_markets", lambda **kwargs: {"status": True, "data": {"markets": rows}})
    event, = connector._search_kalshi("Game", sport)
    assert event["status"] == "mixed"
    assert [row["status"] for row in event["markets"]] == ["active", "closed"]


def test_polymarket_status_preserved_through_market_identity(monkeypatch):
    def closed(**kwargs):
        return {"status": True, "data": {"markets": [{"status": "closed", "sports_market_type": "moneyline"}]}}

    monkeypatch.setattr(polymarket, "search_markets", closed)
    market, = connector._search_polymarket("Game", "mlb")
    assert "not active" in connector._poly_market_identity(market, {}, "away")


def test_a_search_gives_polymarkets_buy_prices(monkeypatch):
    """The listing's own price is the middle of the book: 57.5 cents, where a buyer pays 58."""
    outcomes = [
        {"name": "Mavericks", "price": 0.575, "buy_price": 0.58, "clob_token_id": "a"},
        {"name": "Warriors", "price": 0.425, "buy_price": 0.43, "clob_token_id": "b"},
    ]
    wide = [{"name": "Yes", "price": 0.49}, {"name": "No", "price": 0.51}]
    markets = [{"id": str(i), "status": "active", "outcomes": rows} for i, rows in enumerate((outcomes, wide))]
    monkeypatch.setattr(polymarket, "search_markets", lambda **kwargs: {"status": True, "data": {"markets": markets}})
    # Other callers price the game from its live book, so the listing reaches them as it is.
    plain = connector._search_polymarket("Warriors", "nba")
    assert [[o["price"] for o in market["outcomes"]] for market in plain] == [[0.575, 0.425], [0.49, 0.51]]
    assert all("price_kind" not in market and "buy_price" not in market["outcomes"][0] for market in plain)
    for venue in ("kalshi", "prophetx", "novig", "gemini"):
        monkeypatch.setattr(connector, f"_search_{venue}", lambda *args, **kwargs: [])
    found = connector.search_entity({"params": {"query": "Warriors", "sport": "nba"}})["data"]["polymarket"]
    assert [[o["price"] for o in market["outcomes"]] for market in found] == [[0.58, 0.43], [0.49, 0.51]]
    # A listing's own price is never said to be what a buyer pays.
    assert [market["price_kind"] for market in found] == ["book_ask", "outcome_price"]


def test_inactive_books_cannot_supply_exchange_odds(monkeypatch):
    from sports_skills import novig, prophetx

    def closed(**kwargs):
        market = {
            "id": "offer",
            "event_id": "game",
            "type": "MONEY",
            "status": "closed",
            "selections_available": True,
            "outcomes": [{"name": "Boston", "odds_american": -105}],
        }
        return {"status": True, "data": {"markets": [market]}}

    monkeypatch.setattr(novig, "search_markets", closed)
    monkeypatch.setattr(prophetx, "search_markets", closed)
    monkeypatch.setattr(novig, "get_order_book", lambda **kwargs: pytest.fail("book is closed"))
    nv, = connector._search_novig("Boston", "nba")
    px, = connector._search_prophetx("Boston", "nba")
    assert nv["markets"][0]["book_status"] == "not_requested"
    assert px["markets"][0]["status"] == "closed"
    assert px["markets"][0]["outcomes"] == []


@pytest.mark.parametrize("source", ["kalshi", "polymarket", "novig", "gemini", "espn", "prophetx"])
def test_non_numeric_and_nonfinite_prices_rejected(source):
    for value in (True, "NaN", "inf", "-inf"):
        assert not markets.normalize_price(source=source, price=value)["status"]


def test_public_price_units_and_ranges():
    assert markets.normalize_price(source="kalshi", price=1)["data"]["implied_probability"] == 0.01
    assert markets.normalize_price(source="kalshi", price=0.37)["data"]["implied_probability"] == 0.37
    for source, high in (("kalshi", 101), ("polymarket", 1.1), ("novig", 1.1), ("gemini", 1.1)):
        assert not markets.normalize_price(source=source, price=high)["status"]
        assert not markets.normalize_price(source=source, price=-1)["status"]


@pytest.mark.parametrize("sport", PAIRS)
def test_espn_feed_integrity_reaches_public_board(monkeypatch, sport):
    from copy import deepcopy
    from importlib import import_module

    monkeypatch.setenv(connector.ODDS_CACHE_ENV, "0")
    pair = PAIRS[sport]
    sides = [
        {"homeAway": side, "team": {"id": str(i), "abbreviation": code, "displayName": name}}
        for i, (side, (code, _, name)) in enumerate(zip(("away", "home"), pair), start=1)
    ]
    state = {"name": "STATUS_SCHEDULED", "state": "pre", "completed": False}
    comp = {"date": "2026-11-25T22:00Z", "status": {"type": state}, "competitors": sides}
    event = {"id": "522", "date": comp["date"], "competitions": [comp]}
    feed = {"events": [event]}
    ticker = f"{connector.KALSHI_SERIES[sport]}GAME-26NOV251700{pair[0][1]}{pair[1][1]}"
    contracts = [
        {"ticker": f"{ticker}-{code}", "title": name, "status": "active", "yes_bid": cents, "no_bid": 100 - cents}
        for (_, code, name), cents in zip(pair, (38, 59))
    ]
    market = {"event_ticker": ticker, "title": "Game winner", "markets": contracts}
    if sport in ("cbb", "cfb"):
        # A college listing tied to the game by its codes alone needs the whole day.
        market = {**market, "title": "", "markets": [{**contract, "title": ""} for contract in contracts]}
    provider = import_module(f"sports_skills.{sport}._connector")
    monkeypatch.setattr(provider, "espn_request", lambda *args, **kwargs: feed)
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda *args, **kwargs: ([market], None))
    monkeypatch.setattr(kalshi, "_request", lambda endpoint, params=None, ttl=0: {"events": [market]})

    assert dashboard("board", sport)["moneyline_board"][0]["away_probability"] == 0.38

    def withheld():
        data = dashboard("board", sport)
        assert data["incomplete_sports"] == [sport]
        assert not data["moneyline_board"]

    for field, value in (("coverage", {"completeness": "partial"}), ("count", 2), ("hasMore", True), ("truncated", True)):
        feed[field] = value
        withheld()
        del feed[field]
    clash = deepcopy(event)
    clash["competitions"][0]["competitors"][0]["team"]["abbreviation"] = "OTH"
    feed["events"].append(clash)
    withheld()
    feed["events"].pop()
    sides.insert(0, {"homeAway": "away", "team": {"id": "3", "abbreviation": "OTH"}})
    withheld()
    sides.pop(0)
    state["completed"] = True
    withheld()


@pytest.mark.parametrize("sport", PAIRS)
def test_comparison_requires_same_fixture_and_units_as_board(monkeypatch, slate, sport):
    game = slate[0][sport]["events"][0]
    event = slate[1][sport]
    info = {"id": game["id"], "start_time": game["start_time"], "status": "STATUS_SCHEDULED"}
    summary = {"game_info": info, "competitors": game["competitors"]}
    module = SimpleNamespace(get_game_summary=lambda **kwargs: {"status": True, "data": summary})
    monkeypatch.setattr(connector, "_load_sport_module", lambda sport: module)

    def quotes():
        result = markets.compare_odds(sport=sport, event_id=game["id"])
        return (result.get("data") or {}).get("side_prices", {}).get("away", {}).get("quotes", [])

    assert quotes()[0]["implied_probability"] == 0.01
    info["id"] = "wrong"
    assert not quotes()
    info["id"] = game["id"]
    info["status"] = "STATUS_FINAL"
    assert not quotes()
    info["status"] = "STATUS_SCHEDULED"
    event["markets"][0].update(yes_bid=0.5, no_bid=99.5)
    assert not quotes()
    del event["markets"][0]["yes_bid"], event["markets"][0]["no_bid"]
    ticker = event["event_ticker"]
    event["event_ticker"] = ticker.replace("1700", "1800")
    assert not quotes()
    away, home = (side[1] for side in PAIRS[sport])
    for new_ticker in (ticker.replace("1700", "1800"), ticker.replace(away + home, home + away), ticker.replace("1700", "")):
        event["event_ticker"] = new_ticker
        for market, code in zip(event["markets"], (away, home)):
            market["ticker"] = f"{new_ticker}-{code}"
        assert bool(quotes()) == ("1700" not in new_ticker and "1800" not in new_ticker and sport != "mlb")


def test_polymarket_game_requires_consistent_status_league_start_and_distinct_tokens(monkeypatch):
    row = {
        "id": "313",
        "status": "active",
        "slug": "mlb-tb-bos-2026-11-25",
        "sports_market_type": "moneyline",
        "game_start_time": "2026-11-25T22:00Z",
        "outcomes": [
            {"clob_token_id": "t1", "name": "Tampa Bay Rays", "price": 0.01},
            {"clob_token_id": "t2", "name": "Boston Red Sox", "price": 0.99},
        ],
    }
    feed = [row]
    monkeypatch.setattr(polymarket, "search_markets", lambda **kwargs: {"status": True, "data": {"markets": feed}})
    identity = connector._scheduled_game_identity({
        "home": {"name": "Boston Red Sox", "abbreviation": "BOS"},
        "away": {"name": "Tampa Bay Rays", "abbreviation": "TB"},
        "start_time": row["game_start_time"],
    })

    def candidate():
        return connector._find_poly_game_market("mlb", identity, "home", {})[0]

    assert candidate()
    feed.append(dict(row, status="closed"))
    assert not candidate()
    feed[:] = [dict(row, slug="nhl-tb-bos-2026-11-25")]
    assert not candidate()
    feed[:] = [dict(row, game_start_time=None)]
    assert not candidate()
    feed[:] = [row]
    row["outcomes"][1]["clob_token_id"] = "t1"
    assert not candidate()


LOCATIONS = {
    "Golden State Warriors": ("Golden State", "Warriors"),
    "New York Knicks": ("New York", "Knicks"),
    "Jacksonville Jaguars": ("Jacksonville", "Jaguars"),
    "New York Giants": ("New York", "Giants"),
    "Boston Bruins": ("Boston", "Bruins"),
    "Toronto Maple Leafs": ("Toronto", "Maple Leafs"),
    "Tampa Bay Rays": ("Tampa Bay", "Rays"),
    "Boston Red Sox": ("Boston", "Red Sox"),
    "Seattle Storm": ("Seattle", "Storm"),
    "Indiana Fever": ("Indiana", "Fever"),
    "Michigan Wolverines": ("Michigan", "Wolverines"),
    "Ohio State Buckeyes": ("Ohio State", "Buckeyes"),
    "North Carolina Tar Heels": ("North Carolina", "Tar Heels"),
    "Duke Blue Devils": ("Duke", "Blue Devils"),
}


@pytest.mark.parametrize("sport", PAIRS)
def test_espns_location_and_mascot_keep_every_sports_price(slate, sport):
    """Contracts titled with ESPN's own display names price whether or not ESPN also sends location and mascot."""
    scores, _ = slate
    for competitor in scores[sport]["events"][0]["competitors"]:
        team = competitor["team"]
        team["location"], team["mascot"] = LOCATIONS[team["name"]]
        team["short_name"] = team["location"]
    quote, = dashboard("board", sport)["moneyline_board"]
    assert (quote["away_probability"], quote["home_probability"]) == (0.01, 0.99)
