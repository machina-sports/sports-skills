"""Kalshi books with a bid on one side only, replayed from saved Kalshi replies of 2026-12-22.

Each side's buy price is 100 less the best bid on the other side. When nobody bids one side, nobody
sells the other: that side has no price (None), and its own bid is not shown as one.
"""

import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from sports_skills import markets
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


def rows(events):
    return {row["ticker"].rsplit("-", 1)[1]: (row["yes_price"], row["no_price"]) for event in events for row in event["markets"]}


def test_a_line_only_yes_is_sold_on_is_priced_and_kept_on_the_ladder(sent):
    """PHI27: YES bid 0, NO bid 87. YES is for sale at 13; nobody sells NO."""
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


def test_a_season_name_only_yes_is_sold_on_is_listed_last_at_its_price(sent):
    """MacKinnon: YES offered at 0.2 cents with no YES bid. It was shown 0 and left out of names_listed."""
    result = markets.get_season_odds(sport="nhl", market="mvp")
    (event,) = result["data"]["kalshi"]
    assert [(row["ticker"].rsplit("-", 1)[1], row["yes_price"], row["no_price"]) for row in event["markets"]] == [
        ("CMCDAVID97", 93.6, 7), ("KKAPRIZOV97", 4.2, 98.2), ("MCELEBRINI71", 2.6, 98.9), ("NMACKINNON29", 0.2, None),
    ]  # fmt: skip
    assert result["data"]["names_listed"] == 4


def test_season_names_count_the_books_with_a_yes_price(sent):
    result = markets.get_season_odds(sport="nfl")
    assert result["data"]["names_listed"] == 18
    assert [row["ticker"].rsplit("-", 1)[1] for row in result["data"]["kalshi"][0]["markets"]][:3] == ["SF", "BUF", "CHI"]


def test_a_season_name_bid_at_100_with_nobody_selling_is_not_listed(sent, monkeypatch):
    """Nobody sells either side of a name bid at 100 with no NO bid; it was not listed before either."""
    event = REPLIES["KXNHLHART"]["events"][0]
    pinned = {**event["markets"][0], "yes_bid_dollars": "1.0000", "no_bid_dollars": "0.0000"}
    monkeypatch.setitem(REPLIES, "KXNHLHART", {**REPLIES["KXNHLHART"], "events": [{**event, "markets": [pinned, *event["markets"][1:]]}]})
    result = markets.get_season_odds(sport="nhl", market="mvp")
    assert pinned["ticker"] not in [row["ticker"] for row in result["data"]["kalshi"][0]["markets"]]
    assert result["data"]["names_listed"] == 3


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
    try:
        (event,) = connector._search_kalshi("", "cbb", series_ticker="KXTEST", limit=1000)
    finally:
        del REPLIES["KXTEST"]
    assert (event["markets"][0]["yes_price"], event["markets"][0]["no_price"]) == prices


def test_a_row_without_a_yes_price_is_left_out_of_lines_and_ranked_by_its_one_price():
    assert connector._yes_priced({"yes_price": 13}) and not connector._yes_priced({"yes_price": None})
    assert not connector._yes_priced({}) and not connector._yes_priced({"yes_price": True})
    assert not connector._yes_priced({"yes_price": 0}) and not connector._yes_priced({"yes_price": 100})
    assert connector._buy_price(True) is None and connector._buy_price("13") is None and connector._buy_price(13) == 87
    assert connector._middle({"yes_price": 13, "no_price": None}) == 13
    assert connector._middle({"yes_price": 21, "no_price": 80}) == 20.5
