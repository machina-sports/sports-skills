"""A question's extra words ("bowl game odds") do not hide the listing it is about."""

import pytest

from sports_skills.kalshi import _connector as kalshi

LISTED = {
    "KXNCAAFGAME-26DEC22OKLAWIS": "Oklahoma vs Wisconsin",
    "KXNCAAFGAME-26DEC22OKSTTLSA": "Oklahoma St. vs Tulsa",
    "KXNCAAFTOTAL-26DEC22TORWAS": "Toronto vs Washington: Total Points",
}


def _searcher(monkeypatch, listed, sport="cfb"):
    events = [
        {"event_ticker": ticker, "title": title, "markets": [{"ticker": f"{ticker}-A", "title": "A wins", "status": "active"}]}
        for ticker, title in listed.items()
    ]
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda query, max_events, ttl=60, report=None, budget=None: (events, None))

    def run(query):
        found = kalshi.search_markets({"params": {"sport": sport, "query": query}})
        return [m["event_title"] for m in found["data"]["markets"]]

    return run


@pytest.fixture
def search(monkeypatch):
    return _searcher(monkeypatch, LISTED)


@pytest.mark.parametrize("extra", ["Oklahoma vs Wisconsin bowl game", "Oklahoma Wisconsin odds tonight", "Wisconsin at Oklahoma moneyline"])
def test_extra_words_are_dropped_when_nothing_matches_them(search, extra):
    assert search(extra) == ["Oklahoma vs Wisconsin"]


def test_the_kind_of_market_asked_for_is_kept(monkeypatch):
    # "spread odds" dropped "spread" with "odds" and answered with the winner market.
    search = _searcher(monkeypatch, {**LISTED, "KXNCAAFSPREAD-26DEC22OKLAWIS": "Oklahoma vs Wisconsin: Spread"})
    assert search("Oklahoma Wisconsin spread odds") == ["Oklahoma vs Wisconsin: Spread"]
    assert search("Oklahoma Wisconsin spread") == ["Oklahoma vs Wisconsin: Spread"]
    assert search("Oklahoma Wisconsin total") == []  # no total listed: not the winner market either


@pytest.mark.parametrize(
    "query", ["Dallas Mavericks moneyline odds", "Dallas moneyline tonight", "Dallas Denver moneyline"]
)
def test_moneyline_keeps_only_the_winner_market(monkeypatch, query):
    # A team's name is read before "moneyline" is dropped: the kind must still hold.
    listed = {
        "KXNBAGAME-26DEC22DALDEN": "Dallas vs Denver",
        "KXNBASPREAD-26DEC22DALDEN": "Dallas vs Denver: Spread",
        "KXNBATOTAL-26DEC22DALDEN": "Dallas vs Denver: Total Points",
        "KXNBAPTS-26DEC22DALDEN": "Dallas vs Denver: Points",
    }
    assert _searcher(monkeypatch, listed, "nba")(query) == ["Dallas vs Denver"]


@pytest.mark.parametrize(
    "sport, ticker",
    [
        ("tennis", "KXATPMATCH-26DEC22ALPG2"),
        ("ufc", "KXUFCFIGHT-26DEC22ALPG2"),
        ("f1", "KXF1RACE-26DEC22ALPG2"),
        ("epl", "KXPREMIERLEAGUE-26DEC22ALPG2"),
    ],
)
def test_a_kind_no_series_lists_does_not_hide_the_listing(monkeypatch, sport, ticker):
    assert _searcher(monkeypatch, {ticker: "Alpha vs G2"}, sport)("Alpha moneyline odds") == ["Alpha vs G2"]


def test_a_kind_word_a_title_has_is_tried_before_it_is_dropped(monkeypatch):
    # "Total State odds": the first retry keeps "total" and finds the game; dropping
    # it would leave "State" among the totals and find nothing.
    listed = {"KXNCAAFGAME-26DEC22TSTWIS": "Total State vs Wisconsin", **LISTED}
    assert _searcher(monkeypatch, listed)("Total State odds") == ["Total State vs Wisconsin"]


def test_a_word_a_title_has_still_narrows_the_search(search):
    assert search("Toronto total points") == ["Toronto vs Washington: Total Points"]


def test_only_extra_words_find_nothing(search):
    assert search("bowl game odds") == [] == search("Texas bowl game")


def test_a_team_search_reads_the_whole_list(monkeypatch):
    # College basketball lists 94 games on a weekday; a search saw the first 50.
    # A search reads to the end of the list (None); a bare listing stops at its limit.
    asked = []
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda query, max_events, ttl=60, report=None, budget=None: (asked.append(max_events), ([], None))[1])
    kalshi.search_markets({"params": {"series_ticker": "KXNCAAMBGAME", "query": "Furman"}})
    kalshi.search_markets({"params": {"series_ticker": "KXNCAAMBGAME"}})
    assert asked == [None, 50]
