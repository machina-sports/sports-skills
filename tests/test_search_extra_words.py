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
    ],
)
def test_a_kind_no_series_lists_does_not_hide_the_listing(monkeypatch, sport, ticker):
    assert _searcher(monkeypatch, {ticker: "Alpha vs G2"}, sport)("Alpha moneyline odds") == ["Alpha vs G2"]


def test_moneyline_is_the_sports_winner_list_never_its_futures(monkeypatch):
    # The Premier League's winner list is KXEPLGAME; the title race is not a moneyline.
    assert _searcher(monkeypatch, {"KXPREMIERLEAGUE-26DEC22ALPG2": "Alpha vs G2"}, "epl")("Alpha moneyline odds") == []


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


def _per_list(monkeypatch, listed, failing=()):
    """Each series answers with its own events; a series in ``failing`` answers HTTP 503."""
    read = []

    def fetch(query, max_events, ttl=60, report=None, budget=None):
        series = query.get("series_ticker")
        read.append(series)
        if series in failing:
            return [], {"status": False, "message": "HTTP 503"}
        events = [
            {
                "event_ticker": ticker,
                "title": title,
                "markets": [{"ticker": f"{ticker}-A", "title": line, "status": "active"}],
            }
            for ticker, (title, line) in ((t, v if isinstance(v, tuple) else (v, v)) for t, v in listed.items())
            if series is None or ticker.split("-")[0] == series
        ]
        return events, None

    monkeypatch.setattr(kalshi, "_fetch_events_paged", fetch)
    return read


def _search(sport, query):
    return kalshi.search_markets({"params": {"sport": sport, "query": query}})


def _titles(result):
    return [m["event_title"] for m in (result.get("data") or {}).get("markets", [])]


def test_a_spread_is_not_answered_by_the_winner_list(monkeypatch):
    _per_list(monkeypatch, {"KXNBAGAME-26DEC22DALDEN": "Dallas vs Denver"})
    assert _titles(_search("nba", "Dallas Denver spread")) == []


def test_a_moneyline_is_not_answered_by_spreads_and_totals(monkeypatch):
    _per_list(
        monkeypatch,
        {
            "KXNBASPREAD-26DEC22DALDEN": "Dallas vs Denver: Spread",
            "KXNBATOTAL-26DEC22DALDEN": "Dallas vs Denver: Total",
        },
    )
    assert _titles(_search("nba", "Dallas Denver moneyline")) == []


def test_a_moneyline_is_not_answered_by_a_total(monkeypatch):
    _per_list(monkeypatch, {"KXEPLTOTAL-26DEC22ARSLIV": "Arsenal vs Liverpool: Total Goals"})
    assert _titles(_search("epl", "Arsenal Liverpool moneyline")) == []


def test_a_spread_list_that_failed_is_said(monkeypatch):
    _per_list(monkeypatch, {"KXNCAAFGAME-26DEC22OKLAWIS": "Oklahoma vs Wisconsin"}, failing={"KXNCAAFSPREAD"})
    result = _search("cfb", "Oklahoma Wisconsin spread odds")
    assert result["status"] is False and "KXNCAAFSPREAD failed: HTTP 503" in result["message"]
    assert result["data"]["markets"] == [] and result["data"]["failed_reasons"] == ["KXNCAAFSPREAD failed: HTTP 503"]


def test_a_failure_of_a_list_not_asked_for_is_not_a_gap(monkeypatch):
    _per_list(monkeypatch, {"KXNCAAFSPREAD-26DEC22OKLAWIS": "Oklahoma vs Wisconsin: Spread"}, failing={"KXNCAAFGAME"})
    result = _search("cfb", "Oklahoma Wisconsin spread")
    assert result["status"] is True and _titles(result) == ["Oklahoma vs Wisconsin: Spread"]
    assert "failed_series" not in result["data"]


def test_a_kind_the_sport_never_lists_reads_nothing(monkeypatch):
    read = _per_list(monkeypatch, {})
    result = _search("ucl", "Arsenal Liverpool spread")
    assert result["status"] is True and result["data"]["markets"] == [] and read == []
    assert "Kalshi lists no spread market for ucl" in result["message"]


@pytest.mark.parametrize(
    ("sport", "ticker", "query", "kind"),
    [
        ("ufc", "KXUFCFIGHT-26DEC22ALPBET", "Alpha spread", "spread"),
        ("tennis", "KXATPMATCH-26DEC22ALPBET", "Alpha total", "total"),
        (None, "KXUFCFIGHT-26DEC22ALPBET", "Alpha spread", "spread"),
    ],
)
def test_the_global_feed_judges_each_event_by_its_own_series(monkeypatch, sport, ticker, query, kind):
    # A sport with no Kalshi list of its own is read from the global feed.
    _per_list(monkeypatch, {ticker: "Alpha vs Beta", "KXNBAGAME-26DEC22ALPBET": "Alpha vs Beta"})
    result = kalshi.search_markets({"params": {"sport": sport, "query": query}})
    assert result["status"] is True and result["data"]["markets"] == []
    assert f"no {kind} market among the events read" in result["message"]
    winner = kalshi.search_markets({"params": {"sport": sport, "query": "Alpha moneyline"}})
    assert {m["ticker"].split("-")[0] for m in winner["data"]["markets"]} == {ticker.split("-")[0], "KXNBAGAME"}


def _teams_and_lines():
    for sport, teams in kalshi.KALSHI_TEAMS.items():
        place, nicknames = next(iter(teams.items()))
        for series, words in kalshi.KALSHI_PLAYER_LINES.get(sport, {}).items():
            for word in words:
                yield sport, f"{place} {nicknames[0]}", place, series, word


@pytest.mark.parametrize(("sport", "team", "place", "series", "word"), list(_teams_and_lines()))
def test_a_team_and_a_stat_never_return_another_games_player(monkeypatch, sport, team, place, series, word):
    # A player who shares the team's place name, in a game the team is not in.
    line = f"Joe {place.title()}: 1+ {word}"
    _per_list(monkeypatch, {f"{series}-26DEC22OTHGAM": ("Other vs Game", line)})

    def lines(query):
        return [m["title"] for m in _search(sport, query)["data"]["markets"]]

    assert lines(f"{team} {word}") == []
    assert lines(f"Joe {place} {word}") == [line]


def test_every_player_line_of_the_markets_slate_is_a_player_line_here():
    from sports_skills.markets._connector import PLAYER_PROP_SERIES

    slate = {series for lines in PLAYER_PROP_SERIES.values() for series in lines.values()}
    assert slate <= set(kalshi._PLAYER_LINE_WORDS) == set(kalshi._PLAYER_PROP_SERIES)
    # What the slate calls a line ("threes") is a word that names it here.
    for lines in PLAYER_PROP_SERIES.values():
        for stat, series in lines.items():
            assert set(stat.split("_")) <= set(kalshi._PLAYER_LINE_WORDS[series]), (stat, series)


def test_a_premier_league_goalscorer_line_is_read_with_the_sport(monkeypatch):
    read = _per_list(monkeypatch, {"KXEPLGOAL-26DEC22ARSCHE": ("Arsenal vs Chelsea", "Saka: 1+ goals")})
    assert _titles(_search("epl", "Saka goals")) == ["Arsenal vs Chelsea"]
    assert "KXEPLGOAL" in read


def test_a_kind_whose_only_list_failed_is_an_error(monkeypatch):
    # The winner list read fine but empty; the one spread list failed: nothing is known.
    _per_list(monkeypatch, {}, failing={"KXNCAAFSPREAD"})
    result = _search("cfb", "Oklahoma Wisconsin spread")
    assert result["status"] is False and result["data"]["failed_series"] == ["KXNCAAFSPREAD"]
    assert result["message"] == "No match in the lists that answered; KXNCAAFSPREAD failed: HTTP 503"
