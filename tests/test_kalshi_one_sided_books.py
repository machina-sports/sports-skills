"""Kalshi books with a bid on one side only, replayed from saved Kalshi replies of 2026-12-22.

Each side's buy price is 100 less the best bid on the other side. When nobody bids one side, nobody
sells the other: that side has no price (None), and its own bid is not shown as one.
"""

import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from sports_skills import _espn_base, markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

REPLIES = json.loads((Path(__file__).parent / "fixtures" / "kalshi_one_sided_books.json").read_text())


class Page(io.BytesIO):
    headers = {}


@pytest.fixture
def sent(monkeypatch):
    """Serve the saved reply for each series at the real transport, and keep every URL asked for."""
    urls = []

    def urlopen(request, timeout=None, context=None):
        assert request.get_method() == "GET"
        urls.append(request.full_url)
        series = parse_qs(urlparse(request.full_url).query)["series_ticker"][0]
        return Page(json.dumps(REPLIES.get(series, {"cursor": "", "events": []})).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr(kalshi._rate_limiter, "acquire", lambda: None)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    kalshi._cache.clear()
    yield urls
    kalshi._cache.clear()


@pytest.fixture
def game_day(sent, monkeypatch):
    """Kalshi's saved CHSO-IUIN game book, and ESPN's own scoreboard and summary of that game.

    ESPN's replies were saved while the game was on and are set back to before the tip so that the
    board takes the game; plays, box score and news are left out. Other venues reply with nothing.
    """
    espn = json.loads((Path(__file__).parent / "fixtures" / "espn_cbb_chso_iuin.json").read_text())

    def urlopen(request, timeout=None, context=None):
        assert request.get_method() == "GET"
        url = urlparse(request.full_url)
        if url.netloc == "api.elections.kalshi.com":
            series = parse_qs(url.query)["series_ticker"][0]
            return Page(json.dumps(REPLIES.get(series, {"cursor": "", "events": []})).encode())
        if url.netloc == "site.api.espn.com" and url.path.endswith("/scoreboard"):
            return Page(json.dumps(espn["scoreboard"]).encode())
        if url.netloc == "site.web.api.espn.com" and url.path.endswith("/summary"):
            return Page(json.dumps(espn["summary"]).encode())
        return Page(b"{}")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr(_espn_base, "_cache", {})  # an ESPN day another test read is not this one


def test_a_game_side_nobody_sells_is_not_priced_on_the_board_or_compared(game_day):
    """IU Indy: YES bid 99 and NO bid 0. Nobody sells IU Indy YES, so it has no price, not its bid of 99."""
    game, = markets.get_todays_markets(sport="cbb", date="2026-12-22")["data"]["games"]
    (event,) = game["kalshi_markets"]
    assert rows([event]) == {"IUIN": (None, 1), "CHSO": (1, None)}
    board = markets.get_todays_markets(sport="cbb", date="2026-12-22", view="board")["data"]
    assert board["moneyline_board"] == [] and "kalshi_moneyline" not in board["games"][0]
    compared = markets.compare_odds(sport="cbb", event_id="401911387")["data"]
    assert compared["sources"]["kalshi"] == {
        "outcome": "unmatched",
        "detail": "Kalshi ticker 'KXNCAAMBGAME-26DEC22CHSOIUIN-IUIN' carries no usable yes price",
        "count": 1,
    }
    assert [q["venue"] for side in ("home", "away") for q in compared["side_prices"][side]["quotes"]] == ["espn", "espn"]


@pytest.mark.parametrize(
    "iuin, chso, kinds",
    [(("0.9800", "0.0100"), ("0.0100", "0.9800"), {"home": "buy_yes", "away": "buy_yes"}),
     (("0.9900", "0.0200"), ("0.0100", "0.9800"), {"home": None, "away": "buy_yes"})],
    ids=["both-bid", "home-crossed"],
)  # fmt: skip
def test_a_kalshi_quote_says_whether_it_is_a_buy_price(game_day, monkeypatch, iuin, chso, kinds):
    """The same game with both sides bid: each quote is what a buyer pays. A crossed book shows its bid, unlabelled."""
    reply = REPLIES["KXNCAAMBGAME"]
    (event,) = reply["events"]
    books = {"IUIN": iuin, "CHSO": chso}
    event = {**event, "markets": [
        {**m, "yes_bid_dollars": books[m["ticker"].rsplit("-", 1)[1]][0], "no_bid_dollars": books[m["ticker"].rsplit("-", 1)[1]][1]}
        for m in event["markets"]
    ]}  # fmt: skip
    monkeypatch.setitem(REPLIES, "KXNCAAMBGAME", {**reply, "events": [event]})
    compared = markets.compare_odds(sport="cbb", event_id="401911387")["data"]
    quotes = {side: [q for q in compared["side_prices"][side]["quotes"] if q["venue"] != "espn"] for side in kinds}
    assert {side: [q["price_kind"] for q in quotes[side]] for side in kinds} == {side: [kind] for side, kind in kinds.items()}
    assert [quotes[side][0]["implied_probability"] for side in ("home", "away")] == [0.99, 0.02]


def rows(events):
    return {row["ticker"].rsplit("-", 1)[1]: (row["yes_price"], row["no_price"]) for event in events for row in event["markets"]}


def test_a_line_only_yes_is_sold_on_is_priced_and_kept_on_the_ladder(sent, monkeypatch):
    """PHI27: YES bid 0, NO bid 87. YES is for sale at 13; nobody sells NO."""
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    result = markets.get_game_lines(sport="nba", line="spread", query="Philadelphia", date="2026-12-25")
    (event,) = result["data"]["kalshi"]
    assert rows([event])["PHI27"] == (13, None)
    assert result["message"].startswith("33 of 33 open Kalshi lines")
    assert rows([event])["PHI25"] == (14, 99)  # a two-sided book as before
    assert len(sent) == 1


def test_the_converse_book_prices_no_and_leaves_yes_unpriced(sent):
    """IUIN: YES bid 99, NO bid 0. NO is for sale at 1; nobody sells YES, so 99 is not its price."""
    events = connector._search_kalshi("", "cbb", series_ticker="KXNCAAMBGAME", limit=1000)
    assert rows(events) == {"IUIN": (None, 1), "CHSO": (1, None)}


def test_a_book_without_bids_keeps_what_it_had(sent):
    events = connector._search_kalshi("", "nfl", series_ticker="KXSB", limit=1000)
    priced = rows(events)
    assert priced["ARI"] == (0, 0) and priced["MIA"] == (0, 0)  # finalized, no bid on either side
    assert priced["CLE"] == (1, None)  # NO bid 99 and no YES bid
    assert priced["BUF"] == (17, 84)


HART_SHOWN = [
    ("CMCDAVID97", 93.6, 7), ("KKAPRIZOV97", 4.2, 98.2), ("MCELEBRINI71", 2.6, 98.9), ("CGAUTHIER61", 1.9, 98.9),
    ("LULLMARK35", 1.9, 99), ("QHUGHES43", 1.9, 99.5), ("LDRAISAITL29", 1.2, 99), ("JHUGHES86", 1.8, 99.7),
    ("NKUCHEROV86", 1.9, 99.8), ("JEICHEL9", 1.8, 99.8),
]  # fmt: skip


def shown(result):
    (event,) = result["data"]["kalshi"]
    return [(row["ticker"].rsplit("-", 1)[1], row["yes_price"], row["no_price"]) for row in event["markets"]]


def test_a_season_name_only_yes_is_sold_on_is_counted_at_its_price(sent):
    """MacKinnon: YES offered at 0.2 cents with no YES bid. It was shown 0 and left out of names_bid."""
    events = connector._search_kalshi("", "nhl", series_ticker="KXNHLHART", limit=1000)
    assert rows(events)["NMACKINNON29"] == (0.2, None)
    assert rows(events)["KKAPRIZOV97"] == (4.2, 98.2)  # 100 - 95.8 is 4.200000000000003 unrounded
    result = markets.get_season_odds(sport="nhl", market="mvp")
    assert result["data"]["kalshi"][0]["names_bid"] == 40
    assert shown(result) == HART_SHOWN


def test_names_tied_at_the_cutoff_are_listed_the_same_whatever_order_kalshi_sends(sent, monkeypatch):
    """J. Hughes (1.8/99.7) and Kucherov (1.9/99.8) both have a middle of 1.05, apart by float noise only.

    The narrower spread comes first, then the title and ticker, so the ten names shown do not depend on noise or
    on the order of the reply.
    """
    reply = REPLIES["KXNHLHART"]
    (event,) = reply["events"]
    monkeypatch.setitem(REPLIES, "KXNHLHART", {**reply, "events": [{**event, "markets": event["markets"][::-1]}]})
    assert shown(markets.get_season_odds(sport="nhl", market="mvp")) == HART_SHOWN


def test_rows_tied_on_the_middle_pick_the_narrower_spread_then_the_ticker():
    kucherov = {"ticker": "KXNHLHART-27-NKUCHEROV86", "title": "Hart", "yes_price": 1.9, "no_price": 99.8}
    hughes = {"ticker": "KXNHLHART-27-JHUGHES86", "title": "Hart", "yes_price": 1.8, "no_price": 99.7}
    assert connector._middle(kucherov) != connector._middle(hughes)  # 7e-15 apart
    assert connector._nearest_even([kucherov, hughes]) is hughes and connector._nearest_even([hughes, kucherov]) is hughes
    one_sided = {"ticker": "KXNHLHART-27-A", "title": "Hart", "yes_price": 1.05, "no_price": None}
    assert connector._nearest_even([one_sided, hughes]) is hughes
    twin = {**hughes, "ticker": "KXNHLHART-27-AHUGHES86"}
    assert connector._nearest_even([hughes, twin]) is twin


def test_each_games_main_line_is_the_one_whose_middle_is_nearest_even(sent, monkeypatch):
    """Denver at Golden State totals: 236 (bids 48/46, so 54/52) has a middle of 51 and is the main line.

    232 (bids 52/36, so 64/48) is nearer even by its YES bid, 52, but its middle is 58; 238 (bids 41/48, so 52/59)
    has a middle of 46.5. By the middle, 238 is nearer even than 232.
    """
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    result = markets.get_game_lines(sport="nba", line="total")
    assert [(m["ticker"], m["yes_price"], m["no_price"]) for e in result["data"]["kalshi"] for m in e["markets"]] == [
        ("KXNBATOTAL-26DEC25DENGSW-236", 54, 52)
    ]
    (event,) = connector._search_kalshi("", "nba", series_ticker="KXNBATOTAL", limit=1000)
    rungs = {row["ticker"].rsplit("-", 1)[1]: row for row in event["markets"]}
    assert (rungs["232"]["yes_price"], rungs["232"]["no_price"], rungs["238"]["yes_price"], rungs["238"]["no_price"]) == (
        64, 48, 52, 59,
    )  # fmt: skip
    assert connector._nearest_even([rungs["232"], rungs["238"]]) is rungs["238"]


def test_players_at_the_same_height_are_ordered_by_the_middle():
    # Ana's YES costs more (40 against 38), but Bea's market is higher in the middle (44 against 35).
    ana = {"ticker": "KXNBAPTS-A-25", "title": "Ana: 25+ points", "yes_price": 40, "no_price": 70}
    bea = {"ticker": "KXNBAPTS-B-25", "title": "Bea: 25+ points", "yes_price": 38, "no_price": 50}
    assert connector._main_player_lines([ana, bea], 2) == [bea, ana]


def test_season_names_count_the_books_with_a_yes_price(sent):
    result = markets.get_season_odds(sport="nfl")
    assert result["data"]["kalshi"][0]["names_bid"] == 18
    assert [row["ticker"].rsplit("-", 1)[1] for row in result["data"]["kalshi"][0]["markets"]][:3] == ["SF", "BUF", "CHI"]


def test_a_season_name_bid_at_100_with_nobody_selling_is_not_listed(sent, monkeypatch):
    """Nobody sells either side of a name bid at 100 with no NO bid; season odds names such a row as unreadable."""
    event = REPLIES["KXNHLHART"]["events"][0]
    pinned = {**event["markets"][0], "yes_bid_dollars": "1.0000", "no_bid_dollars": "0.0000"}
    monkeypatch.setitem(REPLIES, "KXNHLHART", {**REPLIES["KXNHLHART"], "events": [{**event, "markets": [pinned, *event["markets"][1:]]}]})
    result = markets.get_season_odds(sport="nhl", market="mvp")
    assert pinned["ticker"] not in [row["ticker"] for row in result["data"]["kalshi"][0]["markets"]]
    assert result["data"]["kalshi"][0]["names_bid"] == 39


@pytest.mark.parametrize(
    "yes_bid, no_bid, prices",
    [("0.2000", "0.7900", (21, 80)), ("0.0000", "0.8700", (13, None)), ("0.9900", "0.0000", (None, 1)),
     ("0.0000", "0.0000", (0, 0)), ("0.6000", "0.5000", (60, 50)), ("1.0000", "0.4000", (60, None)),
     ("0.4000", "1.0000", (None, 60)), ("0.5000", "0.5000", (50, 50)), ("0.0025", "0.9970", (0.3, 99.75))],
    ids=["two-sided", "yes-only", "no-only", "empty", "crossed", "yes-bid-100", "no-bid-100", "touching", "sub-cent"],
)  # fmt: skip
def test_each_side_is_priced_from_the_other_sides_bid(sent, yes_bid, no_bid, prices):
    market = {**REPLIES["KXNCAAMBGAME"]["events"][0]["markets"][0], "yes_bid_dollars": yes_bid, "no_bid_dollars": no_bid}
    REPLIES["KXTEST"] = {"cursor": "", "events": [{**REPLIES["KXNCAAMBGAME"]["events"][0], "markets": [market]}]}
    report = {}
    try:
        (event,) = connector._search_kalshi("", "cbb", report=report, series_ticker="KXTEST", limit=1000)
    finally:
        del REPLIES["KXTEST"]
    assert (event["markets"][0]["yes_price"], event["markets"][0]["no_price"]) == prices
    # Only a book with no bids, or crossed ones, is named as not showing buy prices.
    as_sent = (yes_bid, no_bid) in {("0.0000", "0.0000"), ("0.6000", "0.5000")}
    assert report.get("not_buy_prices", set()) == ({market["ticker"]} if as_sent else set())


def test_a_row_without_a_yes_price_is_left_out_of_lines_and_ranked_by_its_one_price():
    assert connector._yes_priced({"yes_price": 13}) and not connector._yes_priced({"yes_price": None})
    assert not connector._yes_priced({}) and not connector._yes_priced({"yes_price": True})
    assert not connector._yes_priced({"yes_price": 0}) and not connector._yes_priced({"yes_price": 100})
    assert connector._buy_price(True) is None and connector._buy_price("13") is None and connector._buy_price(13) == 87
    assert connector._middle({"yes_price": 13, "no_price": None}) == 13
    assert connector._middle({"yes_price": 21, "no_price": 80}) == 20.5


def _super_bowl(monkeypatch, codes, no_bid_zeroed):
    """The saved KXSB reply cut to ``codes``, with no NO bid on ``no_bid_zeroed``: no NO bid and YES asked at 100, as IUIN's was."""
    (event,) = REPLIES["KXSB"]["events"]
    rows = [m for m in event["markets"] if m["ticker"].rsplit("-", 1)[1] in codes]
    one_sided = {"no_bid_dollars": "0.0000", "yes_ask_dollars": "1.0000"}
    rows = [{**m, **one_sided} if m["ticker"].rsplit("-", 1)[1] in no_bid_zeroed else m for m in rows]
    monkeypatch.setitem(REPLIES, "KXSB", {**REPLIES["KXSB"], "events": [{**event, "markets": rows}]})


def test_a_season_name_bid_on_yes_only_is_listed_after_the_priced_names(sent, monkeypatch):
    """Buffalo bid 16 and Chicago 8 on YES with no NO bid: nobody sells their YES, so they come last, highest bid first."""
    _super_bowl(monkeypatch, ("BUF", "CAR", "CHI", "CIN"), ("BUF", "CHI"))
    result = markets.get_season_odds(sport="nfl")
    (event,) = result["data"]["kalshi"]
    assert shown(result) == [("CIN", 5, 96), ("CAR", 2, 99), ("BUF", None, 84), ("CHI", None, 92)]
    assert (event["names_listed"], event["names_bid"]) == (4, 4)
    assert "leads at 5 cents; top 4 of 4 names with a bid" in result["message"]


def test_a_season_with_yes_bids_only_says_nobody_sells_yes(sent, monkeypatch):
    _super_bowl(monkeypatch, ("BUF", "CHI", "DEN"), ("BUF", "CHI"))
    (event,) = REPLIES["KXSB"]["events"]
    # A row sent with no bid fields at all has no bid on either side: not bid on YES only.
    unbid = [{k: v for k, v in m.items() if k not in ("yes_bid_dollars", "no_bid_dollars")} for m in event["markets"]]
    event["markets"] = [row if row["ticker"].endswith("-DEN") else m for row, m in zip(unbid, event["markets"])]
    result = markets.get_season_odds(sport="nfl")
    assert shown(result) == [("BUF", None, 84), ("CHI", None, 92)]
    assert (result["data"]["kalshi"][0]["names_listed"], result["data"]["kalshi"][0]["names_bid"]) == (3, 2)
    assert "nobody sells YES now; 2 names are bid on YES only" in result["message"]
    assert "leads" not in result["message"] and "no bids" not in result["message"]


@pytest.mark.parametrize(
    "call, key",
    [(lambda: markets.get_game_lines(sport="nba", query="76ers"), "markets:v5:get_game_lines:"),
     (lambda: markets.get_season_odds(sport="nfl"), "markets:v6:get_season_odds:"),
     # An answer from before a scan counted its games would stop the scan of every sport.
     (lambda: markets.scan_ev(sport="nba"), "markets:v5:scan_ev:")],
    ids=["game-lines", "season-odds", "value-scan"],
)  # fmt: skip
def test_an_answer_stored_with_bids_for_prices_is_not_served(sent, monkeypatch, call, key):
    """Answers cached before this change showed a one-sided book's bid as its price: they are not read back."""
    keys = []

    def get(asked, *args, **kwargs):
        keys.append(asked)
        return None

    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    monkeypatch.setattr(connector._shared_cache, "get_or_wait", get)
    monkeypatch.setattr(connector._shared_cache, "put", lambda *args: None)
    monkeypatch.setattr(connector._shared_cache, "release", lambda *args: None)
    call()
    read = [k for k in keys if k.startswith("markets:")]
    assert read and all(k.startswith(key) for k in read)
