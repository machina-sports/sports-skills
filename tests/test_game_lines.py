"""markets.get_game_lines: over/unders and spreads for a night, or the ladder of one game."""

import pytest

from sports_skills import markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector


def _event(series, day, pair, title, rungs):
    """One Kalshi line event; ``rungs`` is ``[(title, yes, no), ...]``."""
    ticker = f"{series}-{day}{pair}"
    return {
        "event_ticker": ticker,
        "title": title,
        "markets": [
            {
                "ticker": f"{ticker}-{i}",
                "title": rung,
                "status": "active",
                "yes_bid_dollars": f"{yes / 100:.4f}",
                "no_bid_dollars": f"{no / 100:.4f}",
            }
            for i, (rung, yes, no) in enumerate(rungs)
        ],
    }


OVERS = [(f"Full Game: Over {n}.5 points scored", yes, 98 - yes) for n, yes in ((200, 96), (220, 71), (228, 49), (240, 22), (260, 3))]
MARGINS = [
    ("Los Angeles L wins by over 9.5 points", 18, 80),
    ("Los Angeles L wins by over 2.5 points", 47, 51),
    ("Denver wins by over 1.5 points", 41, 57),
]


@pytest.fixture
def venue(monkeypatch):
    """Fake Kalshi; ``venue[series]`` is its open events, or an error message."""
    series = {}

    def fetch(query, max_events, ttl=60, report=None, budget=None):
        events = series.get(query["series_ticker"], [])
        return ([], {"error": True, "message": events}) if isinstance(events, str) else (events, None)

    monkeypatch.setattr(kalshi, "_fetch_events_paged", fetch)
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    series["KXNBATOTAL"] = [
        _event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Total Points", OVERS),
        _event("KXNBATOTAL", "26DEC25", "MIABOS", "Miami vs Boston: Total Points", OVERS),
    ]
    series["KXNBASPREAD"] = [_event("KXNBASPREAD", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Spread", MARGINS)]
    return series


def _titles(result):
    return [[m["title"] for m in event["markets"]] for event in result["data"]["kalshi"]]


def test_a_night_gives_each_games_total_and_spread_nearest_even(venue):
    result = markets.get_game_lines(sport="nba", date="2026-12-23")
    assert _titles(result) == [["Full Game: Over 228.5 points scored"], ["Los Angeles L wins by over 2.5 points"]]
    assert [event["line"] for event in result["data"]["kalshi"]] == ["total", "spread"]
    assert result["data"]["kalshi"][0]["markets"][0]["yes_price"] == 51
    assert result["data"]["dates_listed"] == ["2026-12-23", "2026-12-25"]


def test_a_slate_says_that_no_game_is_missing(venue):
    """"16 of 407 lines" read as a part of the slate, and a right "biggest spread" was refused."""
    result = markets.get_game_lines(sport="nba", date="2026-12-23")
    assert result["message"].startswith("The main line of every game listed")
    assert result["message"].endswith("so no game is missing.")


def test_a_price_is_what_a_buyer_pays(venue):
    """The best bid was given as the price, so every pick read one cent less than it costs."""
    line = markets.get_game_lines(sport="nba", date="2026-12-23")["data"]["kalshi"][0]["markets"][0]
    # Bids of 49 for yes and 49 for no: either side costs what the other side's best bid leaves of a dollar.
    assert (line["yes_price"], line["no_price"]) == (51, 51)


def test_the_main_line_is_the_one_nearest_even_in_the_middle_of_its_market(venue):
    """A thin line's buy price can sit nearer 50 than the real main line's."""
    rungs = [("Full Game: Over 220.5 points scored", 20, 49), ("Full Game: Over 228.5 points scored", 52, 46)]
    venue["KXNBATOTAL"] = [_event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Total Points", rungs)]
    assert _titles(markets.get_game_lines(sport="nba", date="2026-12-23", line="total")) == [["Full Game: Over 228.5 points scored"]]


def test_one_game_gives_every_line_that_is_still_in_doubt(venue):
    result = markets.get_game_lines(sport="nba", query="Lakers", line="total")
    assert _titles(result) == [[f"Full Game: Over {n}.5 points scored" for n in (220, 228, 240)]]
    assert result["data"]["lines_listed"] == 5
    assert "below 10 or above 90 cents" in result["message"]


def test_a_ladder_says_which_line_is_the_main_one(venue):
    """"Over or under in the Lakers game?" was answered from the most traded rung, 236.5, with the line at 232.5."""
    result = markets.get_game_lines(sport="nba", query="Lakers")
    total, spread = result["data"]["kalshi"]
    assert total["main_line"] == {"title": "Full Game: Over 228.5 points scored", "yes_price": 51, "no_price": 51}
    assert spread["main_line"]["title"] == "Los Angeles L wins by over 2.5 points"
    # Read first: the ladder is long.
    assert list(total).index("main_line") < list(total).index("markets")
    assert "main_line" in result["message"]


def test_an_over_under_near_even_favors_neither_side_and_a_spread_names_the_favorite(venue):
    """The same prices, over 53 and under 49, were "Slight Under Lean" once and "Lean Over" a minute later.

    Said of a spread too, it turned "Houston by about 6.5" into "doesn't clearly favor either team".
    """
    total = "When both prices of an over/under are near 50 cents, they alone favor neither side: say it is close to even, and pick a side only for a reason you name."
    spread = "The team named in a spread's main_line with both prices from 40 to 60 cents, and not within a cent of the other team's line at that number, is the one Kalshi's market favors, by about that margin, though another book can differ on a close game; prices near 50 cents do not mean that the teams are even."

    def message(**kwargs):
        return markets.get_game_lines(sport="nba", **kwargs)["message"]

    both, one, other = message(query="Lakers"), message(query="Lakers", line="total"), message(query="Lakers", line="spread")
    assert total in both and spread in both
    assert total in one and spread not in one
    assert spread in other and total not in other
    assert total not in message() and spread not in message()


def _games(result):
    return [event["title"] for event in result["data"]["kalshi"]]


def test_a_pro_line_says_which_team_is_at_home(venue):
    """"The Celtics are favored tomorrow at Portland" was read off "Portland vs Boston", beside a field that named Boston the home team."""
    assert _games(markets.get_game_lines(sport="nba", query="Denver")) == [
        "Denver at Los Angeles L: Total Points",
        "Denver at Los Angeles L: Spread",
    ]
    assert _games(markets.get_game_lines(sport="nba", date="2026-12-25")) == ["Miami at Boston: Total Points"]


def test_a_game_on_neutral_ground_keeps_kalshis_title(venue):
    """College games on neutral ground are listed either way round, soccer lists the home team first, and the
    Super Bowl, the one NFL game of February, is at neither team's stadium."""
    venue["KXNCAAMBSPREAD"] = [_event("KXNCAAMBSPREAD", "26DEC23", "ORSTSCU", "Oregon St. vs Santa Clara: Spread", MARGINS)]
    venue["KXEPLTOTAL"] = [_event("KXEPLTOTAL", "26DEC26", "ARSMUN", "Arsenal vs Manchester United: Totals", OVERS)]
    venue["KXNFLTOTAL"] = [
        _event("KXNFLTOTAL", "27JAN31", "BUFDEN", "Buffalo vs Denver: Total Points", OVERS),
        _event("KXNFLTOTAL", "27FEB14", "SEADEN", "Seattle vs Denver: Total Points", OVERS),
    ]
    assert _games(markets.get_game_lines(sport="cbb")) == ["Oregon St. vs Santa Clara: Spread"]
    assert _games(markets.get_game_lines(sport="epl")) == ["Arsenal vs Manchester United: Totals"]
    assert _games(markets.get_game_lines(sport="nfl")) == ["Buffalo at Denver: Total Points", "Seattle vs Denver: Total Points"]


def test_a_game_nearly_decided_has_no_main_line(venue):
    """Late in a 6-3 game the only line left was "Over 10.5 goals" at 1 cent, and it was called the line people mean."""
    venue["KXNBATOTAL"] = [_event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L: Total Points", [OVERS[0], OVERS[-1]])]
    result = markets.get_game_lines(sport="nba", query="Lakers", line="total")
    assert "main_line" not in result["data"]["kalshi"][0] and "main_line" not in result["message"]
    # Its spread is still open, and only that one is named.
    both = markets.get_game_lines(sport="nba", query="Lakers")
    assert ["main_line" in event for event in both["data"]["kalshi"]] == [False, True] and "main_line" in both["message"]


def test_a_slate_has_nothing_but_main_lines(venue):
    assert all("main_line" not in event for event in markets.get_game_lines(sport="nba")["data"]["kalshi"])


def test_no_line_yet_says_which_dates_have_one(venue):
    result = markets.get_game_lines(sport="nba", query="Lakers", date="2026-12-25")
    assert result["status"] is True and result["data"]["kalshi"] == []
    assert result["data"]["dates_listed"] == ["2026-12-23"]
    # "Is the over worth it?" went on to four more lookups and the web, 38 seconds, for a line that was not out.
    assert "not open yet" in result["message"] and "no other lookup has it" in result["message"]
    # "What are the odds for the next Lakers game?" was answered "no odds are open yet" while its winner was at 62%.
    assert "the spread and the total only" in result["message"] and "get_todays_markets for its date" in result["message"]


def test_league_names_are_understood(venue):
    venue["KXEPLTOTAL"] = [
        _event("KXEPLTOTAL", "26DEC26", "AVLLEE", "Aston Villa vs Leeds United: Total Goals", [("Over 2.5 goals scored", 50, 49)])
    ]
    assert _titles(markets.get_game_lines(sport="premier-league", line="total")) == [["Over 2.5 goals scored"]]


def test_a_line_that_could_not_be_read_is_named_and_a_full_outage_is_an_error(venue):
    venue["KXNBASPREAD"] = "HTTP 429"
    assert markets.get_game_lines(sport="nba")["data"]["warnings"] == ["spread lines could not be read: HTTP 429"]
    assert markets.get_game_lines(sport="nba", line="spread")["status"] is False


@pytest.mark.parametrize("bad, choice", [({"sport": "tennis"}, "nba"), ({"sport": "nba", "line": "moneyline"}, "total, spread")])
def test_an_unknown_sport_or_line_lists_the_choices(venue, bad, choice):
    result = markets.get_game_lines(**bad)
    assert result["status"] is False and choice in result["message"]


def test_the_first_lines_send_spreads_and_totals_here():
    # An agent reads only the first line when it picks a command. "Favored by how much?" went to a
    # search of every venue, and "good over bets" to a scan that has no totals.
    first = markets.get_game_lines.__doc__.splitlines()[0]
    assert "favored by how much" in first and "over bets" in first
    assert "not totals or spreads" in markets.scan_ev.__doc__.splitlines()[0]


def test_a_slate_past_a_thousand_lines_keeps_every_game(monkeypatch):
    # 101 college games of ten rungs each: a thousand-line cut before grouping lost a game.
    import json

    rungs = [(f"Full Game: Over {n}.5 points scored", 56 - (n - 145) * 2, 42 + (n - 145) * 2) for n in range(145, 155)]
    games = [_event("KXNCAAMBTOTAL", "26DEC23", f"ABC{n:03d}Z", f"Game {n}", rungs) for n in range(101)]

    def fetch(url, **kwargs):
        body = {"events": games if "KXNCAAMBTOTAL" in url else [], "cursor": ""}
        return json.dumps(body).encode(), None

    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(kalshi, "_http_fetch", fetch)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    result = markets.get_game_lines(sport="cbb", line="total")
    assert result["message"] .startswith("The main line of every game listed, the one nearest an even price: 101 of 1010 ")
    assert len(result["data"]["kalshi"]) == 101
    assert "warnings" not in result["data"]


class TestAnOutageIsNotALineThatIsNotOpen:
    """A failed page or list gave "Kalshi's line ... is not open yet ...: say so."."""

    @staticmethod
    def _lines(monkeypatch, fail, **params):
        import json

        def fetch(url):
            if fail(url):
                return None, {"error": True, "status_code": 503, "message": "HTTP 503"}
            if "cursor=" in url:
                return json.dumps({"events": [], "cursor": ""}).encode(), None
            series = "KXNBATOTAL" if "KXNBATOTAL" in url else "KXNBASPREAD"
            rungs = OVERS if series == "KXNBATOTAL" else MARGINS
            item = _event(series, "26DEC23", "DENLAL", "Denver vs Los Angeles L", rungs)
            return json.dumps({"events": [item], "cursor": "p2"}).encode(), None

        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
        monkeypatch.setattr(kalshi, "_cache", {})
        monkeypatch.setattr(kalshi, "_http_fetch", fetch)
        return markets.get_game_lines(sport="nba", date="2026-12-24", **params)

    def test_a_later_page_that_failed_is_a_warning(self, monkeypatch):
        result = self._lines(monkeypatch, lambda url: "cursor=" in url, line="total")
        assert result["status"] is True
        assert "not open yet" not in result["message"] and "do not say the line is not open" in result["message"]
        assert result["data"]["warnings"] and "503" in result["data"]["warnings"][0]
        assert result["data"]["dates_listed"] == ["2026-12-23"]

    def test_a_list_that_failed_is_not_a_line_that_is_not_open(self, monkeypatch):
        result = self._lines(monkeypatch, lambda url: "cursor=" in url or "KXNBASPREAD" in url)
        assert result["status"] is True
        assert "not open yet" not in result["message"]
        assert any("spread lines could not be read" in w for w in result["data"]["warnings"])

    def test_no_line_on_a_complete_read_still_says_not_open(self, monkeypatch):
        result = self._lines(monkeypatch, lambda url: False, line="total")
        assert result["status"] is True and "not open yet" in result["message"]


def test_a_ladder_with_no_line_in_range_says_which_line_it_shows(venue):
    """The message said lines priced below 10 or above 90 cents were left out while it showed one at 5."""
    venue["KXNBATOTAL"] = [_event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L", [OVERS[0], OVERS[-1]])]
    result = markets.get_game_lines(sport="nba", line="total", query="Lakers")
    prices = [m["yes_price"] for event in result["data"]["kalshi"] for m in event["markets"]]
    assert prices == [5]
    assert "nearest an even price instead" in result["message"]
    venue["KXNBATOTAL"] = [_event("KXNBATOTAL", "26DEC23", "DENLAL", "Denver vs Los Angeles L", OVERS)]
    assert "instead" not in markets.get_game_lines(sport="nba", line="total", query="Lakers")["message"]


def test_a_slate_with_a_series_unread_does_not_say_that_no_game_is_missing(venue):
    venue["KXNBASPREAD"] = "HTTP 503"
    result = markets.get_game_lines(sport="nba", date="2026-12-23")
    assert result["data"]["warnings"]
    assert "no game is missing" not in result["message"]


# Kalshi's books as read on 2026-12-22, as (title, YES bid, NO bid) in cents.
CREIGHTON_XAVIER = [
    ("Full Game: Over 109.5 points scored", 2, 1),
    ("Full Game: Over 117.5 points scored", 74, 18),
    ("Full Game: Over 121.5 points scored", 61, 33),
    ("Full Game: Over 125.5 points scored", 46, 49),
    ("Full Game: Over 129.5 points scored", 32, 64),
    ("Full Game: Over 133.5 points scored", 22, 76),
]
SAN_JOSE_SEATTLE = [
    ("San Jose wins by over 1.5 goals", 32, 67),
    ("Seattle wins by over 1.5 goals", 25, 74),
    ("Seattle wins by over 2.5 goals", 17, 82),
    ("Seattle wins by over 4.5 goals", 1, 34),
]
CORNERSTONE_BOWLING_GREEN = [
    (f"Bowling Green wins by over {n}.5 points", yes, no)
    for n, yes, no in ((60, 0, 35), (55, 4, 36), (50, 11, 6), (45, 17, 7), (40, 33, 8), (35, 33, 4), (30, 94, 0))
]
GRACE_FULLERTON_SPREAD = [
    ("Cal State Fullerton wins by over 45.5 points", 7, 36),
    ("Cal State Fullerton wins by over 40.5 points", 12, 6),
    ("Cal State Fullerton wins by over 35.5 points", 11, 2),
]
GRACE_FULLERTON_TOTAL = [
    (f"Full Game: Over {n}.5 points scored", yes, no)
    for n, yes, no in ((151, 75, 1), (154, 6, 2), (157, 9, 6), (161, 7, 24), (165, 6, 20), (170, 6, 64), (175, 2, 69), (180, 2, 60))
]
CORNERSTONE_BOWLING_GREEN_TOTAL = [
    (f"Full Game: Over {n}.5 points scored", yes, no)
    for n, yes, no in ((151, 11, 2), (154, 11, 10), (157, 6, 35), (161, 6, 49), (165, 5, 64), (170, 5, 64), (175, 0, 61))
]


def _ladder(venue, rungs, series="KXNBATOTAL", title="Denver vs Los Angeles L: Total Points"):
    venue[series] = [_event(series, "26DEC23", "DENLAL", title, rungs)]
    line = "total" if series.endswith("TOTAL") else "spread"
    result = markets.get_game_lines(sport="nba", query="Lakers", line=line)
    return result, result["data"]["kalshi"][0]


def test_the_main_line_is_one_the_answer_shows(venue):
    """Creighton-Xavier's main line was "Over 109.5" at 99 and 98 cents, a line the answer left out."""
    result, event = _ladder(venue, CREIGHTON_XAVIER)
    assert event["main_line"] == {"title": "Full Game: Over 125.5 points scored", "yes_price": 51, "no_price": 54}
    assert event["main_line"]["title"] in [m["title"] for m in event["markets"]]


def test_a_close_line_left_out_is_not_the_main_line(venue):
    """A game whose only close books are priced outside 10 to 90 cents names none of them."""
    result, event = _ladder(venue, [OVERS[0], ("Full Game: Over 230.5 points scored", 4, 36), OVERS[-1]])
    assert [m["yes_price"] for m in event["markets"]] == [64]
    assert "main_line" not in event and "do not name one" in result["message"]


@pytest.mark.parametrize(
    "rungs",
    [CORNERSTONE_BOWLING_GREEN, GRACE_FULLERTON_SPREAD, GRACE_FULLERTON_TOTAL, CORNERSTONE_BOWLING_GREEN_TOTAL],
    ids=["CORNERBGSU-spread", "GRAUNCSF-spread", "GRAUNCSF-total", "CORNERBGSU-total"],
)
def test_a_game_with_every_line_shown_far_apart_has_no_main_line(venue, rungs):
    """Bowling Green's spread was named at 50.5, 94 and 89 cents, beside 60.5 at 65 and 55.5 at 64 and 96."""
    result, event = _ladder(venue, rungs)
    assert "main_line" not in event and event["markets"]
    assert "main_line is" not in result["message"]
    assert "120 cents or less, so none is the line people mean: do not name one." in result["message"]


def test_a_wide_line_beside_a_tight_one_is_not_the_main_line(venue):
    """San Jose-Seattle's 4.5 goals at 66 and 99 cents was named over the puck line at 33 and 68."""
    result, event = _ladder(venue, SAN_JOSE_SEATTLE, "KXNBASPREAD", "Denver vs Los Angeles L: Spread")
    assert event["main_line"] == {"title": "San Jose wins by over 1.5 goals", "yes_price": 33, "no_price": 68}
    assert "do not name one" not in result["message"] and "main_line is" in result["message"]


@pytest.mark.parametrize("main", [(49, 50), (50, 49)])
def test_a_line_with_one_side_for_sale_is_not_the_main_line(venue, main):
    """A YES at 50 with no NO for sale sat at the middle and beat a book at 50 and 51."""
    rungs = [("Full Game: Over 207.5 points scored", *main), ("Full Game: Over 245.5 points scored", 0, 50)]
    _, event = _ladder(venue, rungs)
    assert event["main_line"]["title"] == "Full Game: Over 207.5 points scored"


@pytest.mark.parametrize("other", [(44, 46), (25, 25)], ids=["54-56", "75-75"])
def test_of_two_lines_as_near_even_the_closer_book_is_main(venue, other):
    """Tied at the middle, or a wide book at 50 next to a close one at 49: the close one is main."""
    rungs = [("Full Game: Over 224.5 points scored", *other), ("Full Game: Over 228.5 points scored", 48, 50)]
    _, event = _ladder(venue, rungs)
    assert event["main_line"] == {"title": "Full Game: Over 228.5 points scored", "yes_price": 50, "no_price": 52}


@pytest.mark.parametrize(
    "rung, named",
    [
        (("Full Game: Over 228.5 points scored", 49, 50), True),
        (("Full Game: Over 228.5 points scored", 40, 40), True),  # 60 and 60: as wide as a main line may be
        (("Full Game: Over 228.5 points scored", 40, 39), False),
        (("Full Game: Over 228.5 points scored", 4, 36), False),
        (("Full Game: Over 228.5 points scored", 0, 35), False),
    ],
)
def test_a_single_line_is_main_only_when_both_sides_are_close(venue, rung, named):
    result, event = _ladder(venue, [rung])
    assert ("main_line" in event) is named
    assert ("do not name one" in result["message"]) is not named


def test_kalshis_books_read_over_the_wire_name_only_a_line_shown(monkeypatch):
    """The real transport, answering with the Creighton-Xavier and Bowling Green books."""
    import io
    import json

    books = {
        "KXNCAAMBTOTAL": _event("KXNCAAMBTOTAL", "26DEC22", "CREIXAV", "Creighton vs Xavier: Point Total", CREIGHTON_XAVIER),
        "KXNCAAMBSPREAD": _event(
            "KXNCAAMBSPREAD", "26DEC22", "CORNERBGSU", "Cornerstone University vs Bowling Green: Spread", CORNERSTONE_BOWLING_GREEN
        ),
    }

    def urlopen(request, *args, **kwargs):
        events = [book for series, book in books.items() if f"series_ticker={series}&" in request.full_url + "&"]
        return io.BytesIO(json.dumps({"events": events, "cursor": ""}).encode())

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(kalshi, "_http_fetch", kalshi._live_http_fetch)
    monkeypatch.setattr(kalshi.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(kalshi._rate_limiter, "acquire", lambda: None)
    total = markets.get_game_lines(sport="cbb", query="Creighton", line="total")["data"]["kalshi"][0]
    assert total["main_line"]["title"] == "Full Game: Over 125.5 points scored"
    result = markets.get_game_lines(sport="cbb", query="Bowling Green", line="spread")
    spread = result["data"]["kalshi"][0]
    assert [m["title"] for m in spread["markets"]] == [
        "Bowling Green wins by over 60.5 points",
        "Bowling Green wins by over 55.5 points",
    ]
    assert "main_line" not in spread and "do not name one" in result["message"]
