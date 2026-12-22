"""A question's extra words ("bowl game odds") do not hide the listing it is about."""

import pytest

from sports_skills.kalshi import _connector as kalshi


@pytest.fixture
def search(monkeypatch):
    titles = ["Oklahoma vs Wisconsin", "Oklahoma St. vs Tulsa", "Toronto vs Washington: Total Points"]
    events = [
        {"event_ticker": f"E{n}", "title": title, "markets": [{"ticker": f"E{n}-A", "title": "A wins", "status": "active"}]}
        for n, title in enumerate(titles)
    ]
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda query, max_events, ttl=60, report=None, budget=None: (events, None))

    def run(query):
        found = kalshi.search_markets({"params": {"sport": "cfb", "query": query}})
        return [m["event_title"] for m in found["data"]["markets"]]

    return run


@pytest.mark.parametrize("extra", ["Oklahoma vs Wisconsin bowl game", "Oklahoma Wisconsin odds tonight", "Wisconsin at Oklahoma moneyline"])
def test_extra_words_are_dropped_when_nothing_matches_them(search, extra):
    assert search(extra) == ["Oklahoma vs Wisconsin"]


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
