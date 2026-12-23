"""Futures are found by Polymarket's own search: its league lists hold games, and it names a future its own way."""

import json
import threading
import time
import urllib.parse

import pytest

from sports_skills import markets, polymarket
from sports_skills.markets import _connector as markets_connector
from sports_skills.polymarket import _connector as connector

LEAGUES = [
    {"sport": "nfl", "series": "1", "tags": "1,450,100639"},
    {"sport": "cfb", "series": "2", "tags": "1,100351,100639"},
]


def _market(question, price=0.2, **fields):
    ident = question.replace(" ", "-")
    return {
        "id": ident,
        "question": question,
        "active": True,
        "closed": False,
        "acceptingOrders": True,
        "outcomes": '["Yes", "No"]',
        "outcomePrices": json.dumps([str(price), str(round(1 - price, 4))]),
        "bestBid": price,
        "bestAsk": round(price + 0.01, 4),
        "endDate": "2099-04-01T03:59:00Z",
        **fields,
    }


def _event(title, tags, volume, *rows, **fields):
    return {
        "id": title,
        "title": title,
        "slug": title.lower().replace(" ", "-"),
        "tags": [{"id": ident, "slug": slug} for ident, slug in tags],
        "volume": volume,
        "markets": list(rows),
        **fields,
    }


NFL, SUPER_BOWL, SPORTS = ("450", "nfl"), ("929", "super-bowl"), ("1", "sports")
CHAMPION = _event(
    "Pro Football: 2027 Champion",
    [SPORTS, NFL, SUPER_BOWL],
    78_000_000,
    _market("Will the Arizona Cardinals win the 2027 NFL league championship?", 0, closed=True),
    _market("Will the Buffalo Bills win the 2027 NFL league championship?", 0.09),
    _market("Will the Seattle Seahawks win the 2027 NFL league championship?", 0.21),
    _market("Will the Dallas Cowboys win the 2027 NFL league championship?", 0.3, acceptingOrders=False),
)
GATORADE = _event(
    "Big Game: Gatorade Shower Color", [SPORTS, NFL, SUPER_BOWL], 54_000, _market("Will the Gatorade shower be blue?")
)
COIN = _event("Big Game: Coin toss winner", [SPORTS, NFL, SUPER_BOWL], 300, _market("Will the coin toss winner win?"))
GAME = _event("Seahawks vs. Rams", [SPORTS, NFL], 900, _market("Seahawks vs. Rams", 0.6, sportsMarketType="moneyline"), description="A regular season game.")


@pytest.fixture
def venue(monkeypatch):
    """The league lists ``listed``; Polymarket's own search answers ``found`` ({query: events}), or as ``search`` says."""
    state = {"listed": [GAME], "found": {}, "asked": [], "search": None}

    def fetch(url, limiter, body=None, timeout=30):
        path, _, query = url.partition("?")
        if path.endswith("/prices"):
            return b"{}", None
        if path.endswith("/sports"):
            return json.dumps(LEAGUES).encode(), None
        if path.endswith("/public-search"):
            asked = urllib.parse.parse_qs(query)["q"][0]
            state["asked"].append(asked)
            if state["search"]:
                return state["search"]()
            found = state["found"].get(asked)
            return json.dumps({**({"events": found} if found else {}), "pagination": {"hasMore": False}}).encode(), None
        assert path.endswith(("/events", "/markets")), url
        rows = state["listed"] if path.endswith("/events") else [m for e in state["listed"] for m in e["markets"]]
        return json.dumps(rows).encode(), None

    monkeypatch.setattr(connector, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(connector, "_live_http_fetch", fetch)
    return state


def _questions(result):
    assert result["status"] is True, result
    return [m["question"] for m in result["data"]["markets"]]


def _teams(result):
    return [next((team for team in ("Seahawks", "Bills", "Gatorade", "coin") if team in q), q) for q in _questions(result)]


@pytest.mark.parametrize("sport", ["nfl", None])
def test_a_future_is_found_under_the_name_polymarket_gives_it(venue, sport):
    """ "Show me Polymarket markets for the Super Bowl" was answered "there are none": the lists hold no such name."""
    venue["found"] = {"super bowl": [GATORADE, CHAMPION]}
    result = polymarket.search_markets(query="Super Bowl", sport=sport)
    # The most traded event first, its favorites first; nothing closed or no longer taking orders.
    assert _teams(result) == ["Seahawks", "Bills", "Gatorade"]
    assert result["message"] == (
        "Found 3 markets. Polymarket's own search has 3 with a real price:"
        " Pro Football: 2027 Champion (2); Big Game: Gatorade Shower Color (1)"
    )


def test_enough_names_on_the_lists_do_not_ask_the_search(venue):
    assert _questions(polymarket.search_markets(query="Seahawks", sport="nfl", limit=1)) == ["Seahawks vs. Rams"]
    assert venue["asked"] == []


def test_a_full_list_of_futures_asks_the_search_for_the_favorite(venue):
    """The first 20 "NBA champion" markets, in no order, left out the Spurs, the favorite at 26 cents."""
    venue["listed"] = [_event("Pro Football: 2027 Champion", [SPORTS, NFL], 1, _market("Will the Buffalo Bills win the title?", 0.09))]
    venue["found"] = {"champion": [CHAMPION]}
    result = polymarket.search_markets(query="champion", limit=1)
    assert _teams(result) == ["Seahawks"]


def test_a_games_winner_comes_before_its_other_lines(venue):
    lines = [_market(f"Seahawks vs. Rams: O/U {n}.5", 0.9 - n / 100, sportsMarketType="totals") for n in range(12)]
    game = _event("Seahawks vs. Rams", [SPORTS, NFL], 900, *lines, _market("Seahawks vs. Rams", 0.6, sportsMarketType="moneyline"))
    venue["listed"], venue["found"] = [], {"seahawks rams": [game]}
    assert _questions(polymarket.search_markets(query="Seahawks Rams", limit=5))[0] == "Seahawks vs. Rams"


def test_one_name_on_the_lists_does_not_hide_the_rest(venue):
    """One anthem market on the lists had the name: "Super Bowl" gave that market alone."""
    anthem = _event("Super Bowl anthem", [SPORTS, NFL], 100, _market("Will the anthem last two minutes?"))
    venue["listed"] = [anthem]
    venue["found"] = {"super bowl": [CHAMPION]}
    asked = _questions(polymarket.search_markets(query="Super Bowl", sport="nfl"))
    assert [q[:23] for q in asked] == ["Will the Seattle Seahaw", "Will the Buffalo Bills ", "Will the anthem last tw"]


def test_a_market_nobody_really_prices_is_named_and_not_priced(venue):
    """The Orioles "led" the 2027 World Series at 23 cents: the middle of a 1 cent bid and a 46 cent ask."""
    wide = {"bestBid": 0.01, "bestAsk": 0.46}
    series = _event(
        "MLB World Series Champion 2027",
        [SPORTS],
        7_850,
        _market("Will the Baltimore Orioles win the 2027 World Series?", 0.233, **wide),
        _market("Will the New York Yankees win the 2027 World Series?", 0.105),
        _market("Will the Miami Marlins win the 2027 World Series?", 0.005, bestBid=None, bestAsk=0.01),
    )
    seeds = _event("World Series: Team to advance", [SPORTS], 7_000, _market("Will Boston advance?", 0.5, bestBid=None, bestAsk=1))
    venue["found"] = {"world series": [series, seeds]}
    result = polymarket.search_markets(query="World Series")
    assert [q[9:22] for q in _questions(result)] == ["New York Yank", "Miami Marlins"]
    assert result["message"] == (
        "Found 2 markets. Polymarket's own search has 2 with a real price: MLB World Series Champion 2027 (2)."
        " Open, with nobody really pricing them yet: MLB World Series Champion 2027 (1); World Series: Team to advance (1)"
    )
    venue["found"] = {"world series": [seeds]}
    connector._cache.clear()
    result = polymarket.search_markets(query="World Series")
    assert _questions(result) == []
    assert result["message"] == (
        "Found 0 markets. Open, with nobody really pricing them yet: World Series: Team to advance (1)"
    )


def test_a_list_that_only_mentions_the_words_comes_after_what_the_search_names(venue):
    """ "World Series" gave four esports games whose descriptions had the words, and not the baseball future."""
    venue["listed"] = [_event("Alpha vs. Beta", [SPORTS], 5, _market("Alpha vs. Beta"), description="A super bowl of esports.")]
    venue["found"] = {"super bowl": [GATORADE]}
    assert _questions(polymarket.search_markets(query="Super Bowl")) == ["Will the Gatorade shower be blue?", "Alpha vs. Beta"]


def test_a_word_for_the_outcome_does_not_hide_the_future(venue):
    """Polymarket's search has only the coin toss for "super bowl winner": the future is a "2027 Champion"."""
    venue["found"] = {"super bowl winner": [COIN], "super bowl": [CHAMPION, COIN]}
    assert _teams(polymarket.search_markets(query="Super Bowl winner", sport="nfl")) == ["Seahawks", "Bills", "coin"]
    assert sorted(venue["asked"]) == ["super bowl", "super bowl champion", "super bowl winner"]


def test_a_winner_is_asked_for_as_a_champion_too(venue):
    """ "Premier League winner" found only who qualifies for Europe: the title is "EPL: 2027 Champion"."""
    title = _event("EPL: 2027 Champion", [SPORTS], 29_000_000, _market("Will Arsenal win the 2026-27 English Premier League?"))
    venue["found"] = {"premier league champion": [title]}
    assert len(_questions(polymarket.search_markets(query="Premier League winner"))) == 1
    assert len(_questions(polymarket.search_markets(query="Premier League title"))) == 1


def test_one_word_is_not_what_is_left_of_a_question(venue):
    polymarket.search_markets(query="Heisman winner", sport="cfb")
    assert sorted(venue["asked"]) == ["heisman champion", "heisman winner"]


def test_results_without_the_words_are_not_an_answer(venue):
    """Polymarket's search answers "heisman" with hockey trophies."""
    venue["found"] = {"heisman": [_event("NHL Hart Memorial Trophy Winner", [SPORTS], 80_000, _market("Will Connor McDavid win?"))]}
    result = polymarket.search_markets(query="Heisman")
    assert _questions(result) == []
    assert result["message"] == (
        "Found 0 markets: no open sports market named 'heisman' was found on Polymarket. Say that you could not find one, not that there is none"
    )


def test_a_team_in_the_question_keeps_only_its_own_market(venue):
    venue["found"] = {"seahawks super bowl": [CHAMPION]}
    assert _teams(polymarket.search_markets(query="Seahawks Super Bowl")) == ["Seahawks"]


def test_other_leagues_and_other_subjects_are_left_out(venue):
    senate = _event("Super Bowl host city senate race", [("2", "politics")], 9_000, _market("Will the senator win?"))
    college = _event("Super Bowl of college", [SPORTS, ("100351", "cfb")], 80_000, _market("Will Texas win?"))
    venue["found"] = {"super bowl": [senate, college, GATORADE]}
    assert _questions(polymarket.search_markets(query="Super Bowl", sport="nfl")) == ["Will the Gatorade shower be blue?"]
    assert _questions(polymarket.search_markets(query="Super Bowl")) == ["Will Texas win?", "Will the Gatorade shower be blue?"]


def test_an_event_that_is_over_is_left_out(venue):
    old = _event("Super Bowl LX", [NFL, SUPER_BOWL], 5, _market("Will Seattle win?", endDate="2026-02-09T00:00:00Z"))
    venue["found"] = {"super bowl": [old]}
    assert _questions(polymarket.search_markets(query="Super Bowl")) == []


def test_a_long_event_leaves_room_for_the_next(venue):
    songs = [_market(f"Will song {n:02} be played?", round(0.9 - n / 100, 2)) for n in range(25)]
    venue["found"] = {"super bowl": [_event("Super Bowl halftime", [NFL, SUPER_BOWL], 90_000, *songs), GATORADE]}
    asked = _questions(polymarket.search_markets(query="Super Bowl", limit=12))
    assert asked[:10] == [f"Will song {n:02} be played?" for n in range(10)]
    assert asked[10:] == ["Will the Gatorade shower be blue?", "Will song 10 be played?"]


def _hangs():
    threading.Event().wait(5)
    return b"{}", None


@pytest.mark.parametrize(
    "search", [_hangs, lambda: (None, {"error": True, "status_code": 429, "message": "slow down"}), lambda: (b"[]", None)],
    ids=["slow", "refused", "unreadable"],
)  # fmt: skip
def test_a_failed_search_keeps_the_lists_and_says_so(venue, monkeypatch, search):
    monkeypatch.setattr(connector, "_SEARCH_WAIT", 0.2)
    venue["search"] = search
    venue["listed"] = [_event("Alpha vs. Beta", [SPORTS], 5, _market("Alpha vs. Beta"), description="A super bowl of esports.")]
    started = time.monotonic()
    result = polymarket.search_markets(query="Super Bowl", sport="nfl")
    assert time.monotonic() - started < 2
    assert _questions(result) == ["Alpha vs. Beta"]
    assert result["message"] == "Found 1 markets (1 of 2 reads failed; results incomplete)"
    assert result["data"]["warnings"][0]["stage"] == "search"


def test_a_kind_of_line_or_another_list_is_not_searched_for(venue):
    polymarket.search_markets(query="Super Bowl", sport="nfl", sports_market_types="spreads")
    polymarket.search_markets(query="Super Bowl", tag_id=64)
    polymarket.search_markets(sport="nfl")
    assert venue["asked"] == []


def test_a_game_lookup_does_not_ask_the_search(venue):
    """Prices beside every game of a slate would each wait for it."""
    assert markets_connector._search_polymarket("Jets Bills", "nfl") == []
    assert venue["asked"] == []


def test_a_search_of_every_venue_finds_the_future_and_never_says_there_is_none(venue, monkeypatch):
    for name in ("_search_kalshi", "_search_prophetx", "_search_novig", "_search_gemini"):
        monkeypatch.setattr(markets_connector, name, lambda *args, **kwargs: [])
    result = markets.search_entity(query="Super Bowl", sport="nfl")
    assert result["message"] == (
        "Found 0 market(s) matching 'Super Bowl'. Say that you could not find one, not that there is none."
    )
    venue["found"] = {"super bowl": [CHAMPION]}
    connector._cache.clear()
    assert [row["title"] for row in markets.search_entity(query="Super Bowl", sport="nfl")["data"]["polymarket"]] == [
        "Will the Seattle Seahawks win the 2027 NFL league championship?",
        "Will the Buffalo Bills win the 2027 NFL league championship?",
    ]


def test_a_favorite_is_not_named_when_a_name_without_a_price_has_the_highest_bid(venue):
    """ "Yankees lead" the 2027 World Series, said a reader: 10 cents were bid for the Dodgers, 8 for the Yankees."""
    dodgers = _market("Will the Los Angeles Dodgers win the 2027 World Series?", 0.21, bestBid=0.1, bestAsk=0.32)
    dodgers["groupItemTitle"] = "Los Angeles Dodgers"
    yankees = _market("Will the New York Yankees win the 2027 World Series?", 0.105, bestBid=0.08, bestAsk=0.13)
    title = "MLB World Series Champion 2027"
    venue["found"] = {"world series": [_event(title, [SPORTS], 7_850, dodgers, yankees)]}
    assert polymarket.search_markets(query="World Series")["message"] == (
        f"Found 1 markets. Polymarket's own search has 1 with a real price: {title} (1)."
        f" Open, with nobody really pricing them yet: {title} (1, and the highest bid there is for one of them:"
        " Los Angeles Dodgers, 10¢ bid and 32¢ asked, so say that there is no clear favorite)"
    )
    # Said of the event most traded, the one asked about: not of a side market under it.
    venue["found"] = {"world series": [_event(title, [SPORTS], 7_850, dodgers, yankees), _event("World Series: 2027 title", [SPORTS], 9_000, yankees)]}
    connector._cache.clear()
    assert "no clear favorite" not in polymarket.search_markets(query="World Series")["message"]


def test_the_season_lookup_says_its_prices_are_kalshis():
    """Asked for Polymarket's World Series odds, a reader of the first line took this lookup and found none."""
    line = markets.get_season_odds.__doc__.splitlines()[0]
    assert "Kalshi" in line
    assert "polymarket search_markets" in line
